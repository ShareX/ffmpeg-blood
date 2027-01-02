#!/usr/bin/env python3
"""Runs command lines with smear and with ffmpeg and compares everything that can be seen from outside.

compare.py SMEAR MEDIA LIST [--only TEXT] [--mine] [--json OUT] [--ours] [--silent] [-v]

LIST has one command line on each line, without the word ffmpeg; `#` begins a remark, and `kind | ` may stand in front. A `<` and a name behind the
command send that file to standard input, `|<` through a pipe. Every command runs in two fresh folders with links to the files of MEDIA. The report
says for each who did it, and lists every difference:

    status, files that are only on one side, standard output
    of each new file: streams, times, sizes and contents of the packets; if the contents differ, the decoded samples or pictures
    standard error: for our jobs line by line without addresses, versions and names of the programs (not with --silent), and all of it when ffmpeg did the job

A difference is only let pass when it has a name in NAMED below; docs/dropin.md says what stands behind each name.
"""
import ffmpeg_reference
import argparse, collections, difflib, itertools, json, os, re, shlex, shutil, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image

FF, PROBE = ffmpeg_reference.pair()
TIME = 0.00151          # seconds: a file made by ffmpeg has edits in whole milliseconds
STREAM = ["codec_name", "codec_type", "width", "height", "pix_fmt", "sample_aspect_ratio", "display_aspect_ratio", "sample_rate", "channels", "sample_fmt",
          "bits_per_raw_sample", "r_frame_rate", "avg_frame_rate", "color_range", "color_space", "color_transfer", "color_primaries", "field_order", "profile"]


def probe(path, *more):
    r = subprocess.run([PROBE, "-v", "error", *more, "-show_streams", "-show_format", "-show_packets", "-show_data_hash", "md5", "-of", "json", path],
                       capture_output=True, text=True, errors="replace")
    try:
        return json.loads(r.stdout or "{}")
    except ValueError:
        return {}


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pcm(path, i, rate, channels):
    r = subprocess.run([FF, "-v", "error", "-i", path, "-map", f"0:{i}", "-f", "f32le", "-c:a", "pcm_f32le", "-ar", str(rate), "-ac", str(channels), "-"], capture_output=True)
    return np.frombuffer(r.stdout[: len(r.stdout) // 4 * 4], dtype="<f4")


def pictures(path, i, w, h):
    """One picture after the other, so that a film never lies in memory."""
    n = w * h * 3
    r = subprocess.Popen([FF, "-v", "error", "-i", path, "-map", f"0:{i}", "-f", "rawvideo", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    while len(d := r.stdout.read(n)) == n:
        yield np.frombuffer(d, dtype=np.uint8)
    r.stdout.close()
    r.wait()


def compare_pictures(a, b):
    """Two PNG, JPEG or WebP files, read by Pillow: reading them with ffmpeg takes a process for each."""
    try:
        x, y = Image.open(a), Image.open(b)
    except Exception as e:
        return [("picture file", f"cannot be read: {e}")]
    out = []
    for name, u, v in (("size", x.size, y.size), ("mode", x.mode, y.mode), ("kind", x.format, y.format), ("pictures", getattr(x, "n_frames", 1), getattr(y, "n_frames", 1)),
                       ("bits", *(open(z, "rb").read(25)[24] if x.format == y.format == "PNG" else 8 for z in (a, b))),
                       ("subsampling", *(getattr(z, "layer", None) and tuple(l[1:3] for l in z.layer) for z in (x, y)))):
        if u != v:
            out.append((name, f"{name} {u} not {v}"))
    shape = [z.info.get("aspect") or z.info.get("dpi") for z in (x, y)]
    if x.format in ("PNG", "JPEG"):
        # What the file itself says: the part pHYs, or the units and the density of JFIF.
        d = [open(z, "rb").read(4096) for z in (a, b)]
        shape = [struct.unpack(">IIB", z[z.index(b"pHYs") + 4:][:9]) if b"pHYs" in z else struct.unpack(">BHH", z[13:18]) if z[6:10] == b"JFIF" else None for z in d]
    if shape[0] != shape[1]:
        out.append(("pixel shape", f"pixel shape {shape[0]} not {shape[1]}"))
    if any(k in ("size", "mode") for k, _ in out):
        return out
    u, v = np.asarray(x), np.asarray(y)
    d = u.astype(np.int16) - v
    if d.any():
        db = 10 * np.log10(65025 / np.mean(d.astype(np.float64) ** 2))
        out.append((f"picture {x.format}", f"worst picture {db:.1f} dB apart, at most {np.abs(d).max()} steps"))
    return out


def compare_gifs(a, b):
    out = []
    x, y = Image.open(a), Image.open(b)
    t = []
    for z in (x, y):
        d = []
        for i in range(z.n_frames):
            z.seek(i)
            d.append(z.info.get("duration"))
        t.append(d)
    # A writer may leave out a picture that shows nothing new and give the one before it more time.
    for name, u, v in (("size", x.size, y.size), ("loop", x.info.get("loop"), y.info.get("loop")), ("length", sum(t[0]), sum(t[1])), ("pictures", len(t[0]), len(t[1])), ("delays", t[0], t[1])):
        if u != v:
            out.append((name, f"{name} {str(u)[:60]} not {str(v)[:60]}"))
    if x.size == y.size and len(t[0]) == len(t[1]):
        worst = 99.0
        for i in range(x.n_frames):
            x.seek(i)
            y.seek(i)
            u, v = (np.asarray(z.convert("RGB")).astype(np.int16) for z in (x, y))
            m = np.mean((u - v).astype(np.float64) ** 2)
            worst = min(worst, 99.0 if m == 0 else 10 * np.log10(65025 / m))
        if worst < 99:
            out.append(("picture GIF", f"worst picture {worst:.1f} dB apart"))
    return out


def together(rows):
    """The same finding in many files of one command is told once, with the worst value."""
    seen = {}
    for k, t in rows:
        f, _, rest = t.partition(": ")
        key = (k, re.sub(r"[\d.]+", "#", rest)) if "." in f and " " not in f else (k, t)
        seen.setdefault(key, []).append((k, t))
    out = []
    for v in seen.values():
        worst = min(v, key=lambda r: float(m[1]) if (m := re.search(r"([\d.]+) dB", r[1])) else 0)
        out.append(worst if len(v) == 1 else (worst[0], f"{worst[1]} [{len(v)} files]"))
    return out


def compare_files(a, b, notes):
    try:
        return compare_known(a, b, notes)
    except Exception as e:
        return [("cannot be compared", f"cannot be compared: {type(e).__name__}")]


def compare_samples(u, v, words):
    """Raw video of both programs, as bytes; samples of 10 bits take two."""
    if u == v:
        return []
    if len(u) != len(v):
        return [("raw length", f"raw video has {len(u)} bytes, not {len(v)}")]
    m, n = (z.find(b"\n") if z.startswith(b"YUV4MPEG2") else 0 for z in (u, v))
    if u[:m] != v[:n]:
        return [("raw front", f"raw video begins with {u[:m]} not {v[:n]}")]
    deep = "10le" in words
    x, y = (np.frombuffer(z, "<u2" if deep else np.uint8).astype(np.int32) for z in (u, v))
    d = x - y
    db = 10 * np.log10((1023 if deep else 255) ** 2 / np.mean(d.astype(np.float64) ** 2))
    return [("raw samples", f"raw samples: worst picture {db:.1f} dB apart, at most {np.abs(d).max()} steps")]


def compare_known(a, b, notes=None):
    """Differences between the file a of smear and b of ffmpeg: (name, text)."""
    # A playlist stands for its pieces, whose bytes may differ.
    if re.search(r"\.(yuv|raw|rgb|y4m)$", a) and "s16le" not in str(notes):
        return compare_samples(open(a, "rb").read(), open(b, "rb").read(), "10le" if re.search(r"10\.(mp4|mov|mkv|webm)", str(notes)) and "pix_fmt" not in str(notes) else "")
    if open(a, "rb").read() == open(b, "rb").read() and not a.endswith(".m3u8"):
        return []
    out = []
    if a.endswith((".png", ".jpg", ".jpeg", ".webp")):
        return compare_pictures(a, b)
    if a.endswith(".gif"):
        return compare_gifs(a, b)
    if a.endswith(".raw"):
        u, v = (np.frombuffer(open(f, "rb").read(), "<i2").astype(float) for f in (a, b))
        if len(u) != len(v):
            return [("samples", f"{len(u)} samples, not {len(v)}")]
        return [("sound raw", f"steps of 16 bit apart: most {np.abs(u - v).max():.2f}, mean {np.sqrt(np.mean((u - v) ** 2)):.3f}, level {np.sqrt(np.mean(v * v)):.0f}")]
    if a.endswith(".m3u8") and open(a).read() != open(b).read():
        u, v = open(a).read().split("\n"), open(b).read().split("\n")
        # ffmpeg counts in 1/90000 s and tells millionths.
        length = lambda l: float(l[8:-1]) if l.startswith("#EXTINF:") else None
        far = [i for i in range(min(len(u), len(v))) if u[i] != v[i] and (length(u[i]) is None or length(v[i]) is None or abs(length(u[i]) - length(v[i])) > 0.000012)]
        if len(u) == len(v) and not far:
            return []
        if len(u) == len(v) and far == [max(i for i, l in enumerate(u) if l.startswith("#EXTINF"))]:
            return [("last piece", f"length {u[far[0]][8:-1]} not {v[far[0]][8:-1]}")]
        return [("text", f"{os.path.basename(a)} has other lines")]
    p, q = probe(a), probe(b)
    fa, fb = p.get("format", {}), q.get("format", {})
    for k in ("format_name", "nb_streams"):
        if fa.get(k) != fb.get(k):
            out.append((k, f"{k} {fa.get(k)} not {fb.get(k)}"))
    for k in ("duration", "start_time"):
        x, y = num(fa.get(k)), num(fb.get(k))
        if (x is None) != (y is None) or (x is not None and abs(x - y) > TIME):
            out.append((k, f"{k} {x} not {y}"))
    ta = {k.lower(): v for k, v in fa.get("tags", {}).items()}
    tb = {k.lower(): v for k, v in fb.get("tags", {}).items()}
    for k in sorted(set(ta) | set(tb)):
        if ta.get(k) != tb.get(k):
            out.append(("tag " + k, f"tag {k}: {ta.get(k)} not {tb.get(k)}"))
    sa, sb = p.get("streams", []), q.get("streams", [])
    if len(sa) != len(sb):
        return out + [("streams", f"{len(sa)} streams, not {len(sb)}")]
    pa, pb = collections.defaultdict(list), collections.defaultdict(list)
    for d, x in ((pa, p), (pb, q)):
        for k in x.get("packets", []):
            d[k["stream_index"]].append(k)
    if a.endswith((".mp4", ".mov", ".m4a")):
        # ffprobe hides packets that no edit shows, so the plain tables are compared too.
        u, v = (collections.Counter((k["stream_index"], k.get("data_hash")) for k in probe(f, "-ignore_editlist", "1").get("packets", [])) for f in (a, b))
        if u != v and all(x.get("codec_name") == y.get("codec_name") for x, y in zip(sa, sb)):
            out.append(("hidden packets", f"{sum((u - v).values())} packets more and {sum((v - u).values())} fewer in the tables"))
    for i, (x, y) in enumerate(zip(sa, sb)):
        for k in STREAM:
            if x.get(k) != y.get(k):
                if k == "avg_frame_rate" and "0/0" not in (x.get(k), y.get(k)):
                    (a1, b1), (a2, b2) = (map(int, z[k].split("/")) for z in (x, y))
                    out.append((k, f"stream {i} {k} {a1 / b1:.5f} not {a2 / b2:.5f}"))
                    continue
                out.append((k, f"stream {i} {k} {x.get(k)} not {y.get(k)}"))
        for k in ("start_time", "duration"):
            u, v = num(x.get(k)), num(y.get(k))
            if (u is None) != (v is None) or (u is not None and abs(u - v) > TIME):
                out.append((k, f"stream {i} {k} {u} not {v}"))
        xa, xb = x.get("tags", {}), y.get("tags", {})
        for k in sorted(set(xa) | set(xb)):
            if xa.get(k) != xb.get(k):
                out.append(("stream tag " + k, f"stream {i} tag {k}: {xa.get(k)} not {xb.get(k)}"))
        for k in ("disposition", "side_data_list"):
            if x.get(k) != y.get(k):
                out.append((k, f"stream {i} {k} differs: {x.get(k)} not {y.get(k)}"))
        m, n = pa[i], pb[i]
        same = [k.get("data_hash") for k in m] == [k.get("data_hash") for k in n]
        lossless = x.get("codec_type") == "video" or same
        if len(m) != len(n) and lossless:
            out.append(("packets", f"stream {i}: {len(m)} packets, not {len(n)}"))
        elif lossless:
            for f in ("pts_time", "dts_time"):
                far = [(k.get(f), l.get(f)) for k, l in zip(m, n) if (num(k.get(f)) is None) != (num(l.get(f)) is None) or (num(k.get(f)) is not None and abs(num(k[f]) - num(l[f])) > TIME)]
                by = [num(u) - num(v) for u, v in far if num(u) is not None and num(v) is not None]
                if far and len(far) == len(m) == len(by) and max(by) - min(by) < TIME:
                    out.append((f, f"stream {i}: {f} of all packets by {sum(by) / len(by):.3f} s"))
                elif far and by:
                    # In a transport stream only the first packet of a group has a time of its own.
                    if len(by) != len(far):
                        out.append(("no " + f, f"stream {i}: {len(far) - len(by)} packets have a {f} on one side only"))
                    out.append((f, f"stream {i}: {f} of {len(far)} packets by {min(by):.3f} to {max(by):.3f} s"))
                elif far:
                    out.append((f, f"stream {i}: {len(far)} packets with another {f}, first {far[0]}"))
            if [k["flags"][0] for k in m] != [k["flags"][0] for k in n]:
                out.append(("keys", f"stream {i}: other key packets"))
        if same:
            continue
        if x.get("codec_type") == "audio":
            if x.get("sample_rate") != y.get("sample_rate") or x.get("channels") != y.get("channels"):
                continue
            u, v = pcm(a, i, x["sample_rate"], x["channels"]), pcm(b, i, x["sample_rate"], x["channels"])
            if len(u) != len(v):
                out.append(("samples", f"stream {i}: {len(u) // x['channels']} samples not {len(v) // x['channels']}"))
            k = min(len(u), len(v))
            d = (u[:k] - v[:k]) * 32768
            if k and d.any():
                rms, level = float(np.sqrt(np.mean(d * d))), float(np.sqrt(np.mean((v[:k] * 32768) ** 2)))
                out.append((f"sound {x['codec_name']}", f"stream {i}: steps of 16 bit apart: most {np.abs(d).max():.2f}, mean {rms:.3f}, later {float(np.sqrt(np.mean(d[5000 * x['channels']:] ** 2))) if k > 5000 * x['channels'] else 0:.3f}, level {level:.0f}"))
        elif x.get("codec_type") == "video" and x.get("width") == y.get("width") and x.get("height") == y.get("height"):
            worst, most, count = 999.0, 0, [0, 0]
            for u, v in itertools.zip_longest(pictures(a, i, x["width"], x["height"]), pictures(b, i, x["width"], x["height"])):
                count[0] += u is not None
                count[1] += v is not None
                if u is None or v is None or np.array_equal(u, v):
                    continue
                d = u.astype(np.int16) - v
                worst = min(worst, 10 * np.log10(65025 / np.mean(d.astype(np.float32) ** 2)))
                most = max(most, int(np.abs(d).max()))
            if count[0] != count[1]:
                out.append(("pictures", f"stream {i}: {count[0]} pictures, not {count[1]}"))
            if most:
                out.append((f"picture {x['codec_name']}", f"stream {i}: worst picture {worst:.1f} dB apart, at most {most} steps"))
    return out


def clean(t):
    t = re.sub(r"ffmpeg-\d+-\d+\.log", "ffmpeg-TIME.log", re.sub(r"0x[0-9a-f]+", "0x", t).replace("\r", "\n"))
    t = re.sub(r"(speed|fps|bench|elapsed|utime|stime|rtime|maxrss)= *\S+", r"\1=", t)
    # The lines with the state so far come as often as time allows.
    t = re.sub(r"(?m)^(frame|size|bitrate|total_size|out_time\w*|dup_frames|drop_frames|progress|stream_\S*q|fps|speed)=.*$", "", t)
    return re.sub(r"\n+", "\n", t)


def spoken(t):
    """The description of input and output and the messages around it, line by line: without the state so far, addresses, versions and the names of the programs."""
    t = "\n".join(l for l in t.replace("\r", "\n").split("\n") if not l.startswith("smear: "))
    t = re.sub(r"0x(0|[0-9a-f]{6,})\]", "0x]", t)
    # Of the last line with the state: the number of pictures, the time and what was shown twice.
    state = re.findall(r"frame=.*?speed=", t)[-1:]
    doubled = re.findall(r"frame= *\d+|time=\S+|dup=\d+ drop=\d+", state[0]) if state else []
    t = re.sub(r"(?:frame= *\d+ +fps=.*?)?L?size=.*?speed= *\S+ *", "", t)
    head, mark, tail = t.partition("Output #0")
    # Our own names stand in the output only; what the input says about its encoder has to be the same.
    tail = re.sub(r"smear|Lav[cf]60\.\d+\.\d+", "WRITER", tail)
    head = re.sub(r"(?m)^(ffmpeg version|  built with|  configuration:|  lib\w+) .*$", r"\1", head)
    lines = doubled + [l.rstrip() for l in (head + mark + tail).split("\n")]
    # Ours reads no keys, so it does not offer them.
    return [re.sub(r"muxing overhead: \S+", "muxing overhead", l) for l in lines if l and not l.startswith("Press [q]")]


def compare_spoken(a, b):
    u, v = spoken(a), spoken(b)
    out = []
    for kind, i, j, k, l in difflib.SequenceMatcher(None, u, v, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        for x, y in itertools.zip_longest(u[i:j], v[k:l]):
            out.append(("text", f"{x} not {y}" if x and y else f"{x} is not in ffmpeg's" if x else f"no {y}"))
    # The time in the last line of jobs without pictures of their own, in seconds.
    ends = [re.findall(r"size=\s*\S+ time=(-?)(\d+):(\d+):([\d.]+)", t.replace("\r", "\n"))[-1:] for t in (a, b)]
    if ends[0] and ends[1] and "frame=" not in a:
        x, y = ((-1 if m[0][0] else 1) * (int(m[0][1]) * 3600 + int(m[0][2]) * 60 + float(m[0][3])) for m in ends)
        if x != y:
            out.append(("last time", f"last time {x:.2f} s not {y:.2f}"))
    return out


def run(tool, words, media, stdin, piped, env):
    d = tempfile.mkdtemp(dir=os.environ.get("ROOM", os.path.dirname(media)))
    for f in os.listdir(media):
        os.link(os.path.join(media, f), os.path.join(d, f)) if os.stat(media).st_dev == os.stat(d).st_dev else os.symlink(os.path.join(media, f), os.path.join(d, f))
    # A file that is written to is a real copy, so that a program that replaces its own input is found out.
    for f in {os.path.basename(w) for w in words[-1:]} & set(os.listdir(d)):
        if os.path.isfile(os.path.join(media, f)):
            os.remove(os.path.join(d, f))
            shutil.copyfile(os.path.join(media, f), os.path.join(d, f))
    before = set(os.listdir(d))
    src = open(os.path.join(d, stdin), "rb") if stdin else subprocess.DEVNULL
    if stdin and piped:
        cat = subprocess.Popen(["cat", stdin], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        src = cat.stdout
    try:
        r = subprocess.run([tool, *words], cwd=d, stdin=src, capture_output=True, timeout=120, env=env)
        status, so, se = r.returncode, r.stdout, r.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        status, so, se = "timeout", b"", ""
    new = sorted(os.path.relpath(os.path.join(p, f), d) for p, _, fs in os.walk(d) for f in fs)
    new = [f for f in new if f not in before]
    changed = [f for f in before if os.path.exists(os.path.join(d, f)) and os.path.isfile(os.path.join(media, f)) and not os.path.samefile(os.path.join(d, f), os.path.join(media, f))]
    return dict(dir=d, status=status, out=so, err=se, files=sorted(set(new + changed)))


def one(line, a):
    kind, text = line.split(" | ", 1) if " | " in line and not line.startswith("-") else ("", line)
    stdin, piped = None, False
    if m := re.search(r" (\|?)< (\S+)$", text):
        piped, stdin, text = bool(m[1]), m[2], text[: m.start()]
    words = shlex.split(text) if a.shell else [w for w in shlex.split(text)]
    env = {**os.environ, "SMEAR_SAY": "1", "SMEAR_FFMPEG": FF}
    if a.ours:
        env["SMEAR_USE"] = "ours"
    x = run(a.tool, words, a.media, stdin, piped, env)
    y = run(FF, words, a.media, stdin, piped, {k: v for k, v in os.environ.items() if not k.startswith("SMEAR")})
    said = [l for l in x["err"].splitlines() if l.startswith("smear: ")]
    ours = any(l.startswith("smear: done by smear") for l in said)
    who = said[-1].removeprefix("smear: ") if said else "?"
    diffs = []
    if x["status"] != y["status"]:
        diffs.append(("status", f"status {x['status']} not {y['status']}"))
    # -report names its log after the second in which it began.
    timed = lambda z: {re.sub(r"^ffmpeg-\d+-\d+\.log$", "ffmpeg-TIME.log", f) for f in z["files"]}
    for f in sorted(timed(x) ^ timed(y)):
        diffs.append(("files", f"{f} only from {'smear' if f in x['files'] else 'ffmpeg'}"))
    for f in set(x["files"]) & set(y["files"]):
        u, v = (os.stat(os.path.join(z["dir"], f)).st_mode for z in (x, y))
        if u != v:
            diffs.append(("rights", f"{f} has the rights {u:o} not {v:o}"))
    if ours:
        if x["out"] != y["out"] and "f32le" in words:
            x["out"], y["out"] = ((np.frombuffer(z["out"], "<f4") * 32768).round().astype("<i2").tobytes() for z in (x, y))
        if x["out"] != y["out"]:
            u, v = np.frombuffer(x["out"][: len(x["out"]) // 2 * 2], "<i2").astype(float), np.frombuffer(y["out"][: len(y["out"]) // 2 * 2], "<i2").astype(float)
            if "rawvideo" in words or "yuv4mpegpipe" in words:
                diffs += compare_samples(x["out"], y["out"], "")
            elif len(x["out"]) != len(y["out"]):
                diffs.append(("stdout", f"standard output has {len(x['out'])} bytes, not {len(y['out'])}"))
            elif not re.search(rb"progress=", x["out"]):
                diffs.append(("sound stdout", f"standard output, as 16 bit: most {np.abs(u - v).max():.0f}, mean {np.sqrt(np.mean((u - v) ** 2)):.3f}, level {np.sqrt(np.mean(v * v)):.0f}"))
        if not a.silent:
            diffs += compare_spoken(x["err"], y["err"])
        both = sorted(set(x["files"]) & set(y["files"]))
        if any(f.endswith(".m3u8") for f in both):
            both = [f for f in both if not f.endswith(".ts")]
        with ThreadPoolExecutor(2) as e:
            for f, d in zip(both, e.map(lambda f: compare_files(os.path.join(x["dir"], f), os.path.join(y["dir"], f), words), both)):
                diffs += d if len(x["files"]) == 1 else [(k, f"{f}: {t}") for k, t in d]
    else:
        if clean(x["out"].decode(errors="replace")) != clean(y["out"].decode(errors="replace")):
            diffs.append(("stdout", "standard output differs"))
        mine = "\n".join(l for l in x["err"].splitlines() if not l.startswith("smear: "))
        # Several threads of ffmpeg write, in another order each time.
        if sorted(clean(mine).split("\n")) != sorted(clean(y["err"]).split("\n")) and clean(mine).strip() != clean(y["err"]).strip():
            # Some messages come from several threads and in another number each time: then ffmpeg does not agree with itself either.
            # So ffmpeg is asked up to forty times more, until it says what it said to us. Where it never says the same twice, as with a time of day, there is nothing to compare.
            again = 0
            for n in range(40):
                z = run(FF, words, a.media, stdin, piped, {k: v for k, v in os.environ.items() if not k.startswith("SMEAR")})
                shutil.rmtree(z["dir"], ignore_errors=True)
                if sorted(clean(z["err"]).split("\n")) == sorted(clean(mine).split("\n")):
                    break
                again += clean(z["err"]).strip() == clean(y["err"]).strip()
                if n == 5 and not again:
                    break
            else:
                diffs.append(("stderr", "standard error differs"))
        for f in set(x["files"]) & set(y["files"]):
            u, v = open(os.path.join(x["dir"], f), "rb").read(), open(os.path.join(y["dir"], f), "rb").read()
            # Some formats have a random number in every file, so what ffprobe sees counts.
            if u != v:
                diffs += [(k, f"{f}: {t}") for k, t in compare_files(os.path.join(x["dir"], f), os.path.join(y["dir"], f), None)]
    if a.keep:
        diffs.append(("kept", f"{x['dir']} {y['dir']}"))
    else:
        for z in (x, y):
            shutil.rmtree(z["dir"], ignore_errors=True)
    diffs = together(diffs)
    return dict(kind=kind, command=text, ours=ours, who=who, status=y["status"], differences=diffs)


def mine(line, a):
    text = line.split(" | ", 1)[1] if " | " in line and not line.startswith("-") else line
    d = tempfile.mkdtemp(dir=os.path.dirname(a.media))
    for f in os.listdir(a.media):
        os.link(os.path.join(a.media, f), os.path.join(d, f))
    r = subprocess.run([a.tool, *shlex.split(text)], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env={**os.environ, "SMEAR_SAY": "1", "SMEAR_FFMPEG": "/bin/true"})
    shutil.rmtree(d, ignore_errors=True)
    return b"done by smear" in r.stderr


def named():
    """The differences that docs/dropin.md names: a pattern for the job and the command, one for the difference, and how large it may be."""
    out = []
    for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "named.txt")):
        if l.strip() and not l.startswith("#"):
            job, name, limit, _ = [w.strip() for w in l.split(" | ", 3)]
            out.append((re.compile(job), re.compile(name), limit))
    return out


def fits(limit, text):
    """`near 0.1`: the two numbers are no further apart; `by 0.03`: all times by at most so many seconds; `mean 0.5`: at most half a step on average; `most 1`: no sample is further apart; `later 0.05`: the same without the first 5000 samples; `share 0.01`: the mean is at most a hundredth of the level; `dB 40`: no picture is further apart."""
    if limit == "-":
        return True
    kind, x = limit.split()
    text = re.sub(r" \[\d+ files\]$", "", text)
    find = lambda p: (m := re.search(p, text)) and float(m[1])
    if kind == "near":
        u, v = find(r"(-?[\d.]+) \w* ?not"), find(r"(-?[\d.]+)$") if "samples" not in text else find(r"not (\d+)")
        return u is not None and v is not None and abs(u - v) <= float(x)
    if kind == "by":
        m = re.search(r"by (-?[\d.]+)(?: to (-?[\d.]+))? s", text)
        return bool(m) and all(abs(float(v)) <= float(x) for v in m.groups() if v)
    if kind == "dB":
        v = find(r"worst picture ([\d.]+) dB")
        return v is not None and v >= float(x)
    if kind == "most":
        v = find(r"most ([\d.]+)")
        return v is not None and v <= float(x)
    if kind == "later":
        v = find(r"later ([\d.]+)")
        # A number with a colon: a share of the level instead of steps.
        return v is not None and v <= (float(x) if ":" not in x else float(x.strip(":")) * find(r"level (\d+)"))
    mean, level = find(r"mean ([\d.]+)"), find(r"level (\d+)")
    return mean is not None and mean <= (float(x) if kind == "mean" else float(x) * level)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tool"); p.add_argument("media"); p.add_argument("list")
    p.add_argument("--only"); p.add_argument("--json"); p.add_argument("--ours", action="store_true"); p.add_argument("--mine", action="store_true"); p.add_argument("--keep", action="store_true")
    p.add_argument("--silent", action="store_true"); p.add_argument("--shell", action="store_true"); p.add_argument("-v", action="store_true"); p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args()
    a.tool, a.media = os.path.abspath(a.tool), os.path.abspath(a.media)
    lines = [l.rstrip("\n") for l in open(a.list) if l.strip() and not l.startswith("#")]
    if a.only:
        lines = [l for l in lines if a.only in l]
    if a.mine:
        # Only commands that smear does itself.
        lines = [l for l in lines if mine(l, a)]
    allowed = named()
    with ThreadPoolExecutor(a.jobs) as e:
        rows = list(e.map(lambda l: one(l, a), lines))
    bad = 0
    for r in rows:
        left = [t for k, t in r["differences"] if k == "kept" or not any(j.search(r["who"] + " :: " + r["command"]) and n.fullmatch(re.sub(r": \S+\.\w+: ", ": ", k + ": " + t, count=1)) and fits(m, t) for j, n, m in allowed)]
        r["unnamed"] = [t for t in left if not t.startswith("/")]
        bad += bool(r["unnamed"])
        if left or a.v:
            print(("ours  " if r["ours"] else "ffmpeg"), r["command"], "->", r["who"])
            for t in (left if not a.v else [t for _, t in r["differences"]]):
                print("        ", t[:300])
    print(f"{len(rows)} commands, {sum(r['ours'] for r in rows)} done by smear, {bad} with a difference that has no name")
    if a.json:
        json.dump(rows, open(a.json, "w"), indent=1)
    sys.exit(bad > 0)


main()
