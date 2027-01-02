#!/usr/bin/env python3
"""Times the plain Blood tools against ffmpeg on the Mac.

  mac-tools.py JOB... MEDIA_DIR BIN_DIR OUT.jsonl

JOB is one of the names in JOBS below, or a tool for all of its jobs: mp4, gif, mkv, loud, hls, mp3. The inputs come from
scripts/mac-media.sh. Use the pinned FFmpeg pair plus lame and mpg123 on PATH.

The commands of a job take turns, and the one that starts changes. One round warms up, five count. Before each
command, outside the time, its old output is removed, what was written is flushed and the input is read, so
that it is in the page cache. A job starts when the load (one minute) is below 3; it waits ten minutes for that
at most and says so. Each line of OUT.jsonl is one command of one job: median, range, processor seconds, highest
memory of all its processes together, and the load before each run.

"threads" runs a tool with BLOOD_THREADS from 1 to 10. macOS has no way to bind a program to a core, so "one core" is
one thread, which macOS puts on a performance core.
"""
import json, os, shutil, statistics, subprocess, sys, time

from bench_reference import ref

FFMPEG, FFPROBE = ref.pair()
FF = "ffmpeg -v error -nostdin -y"
MUTE = subprocess.DEVNULL
# Seconds of rest before a command that writes a gigabyte. sync does not wait on macOS, and after many such
# files in a row single runs took three times as long.
SETTLE = 2


def commands(job, m, b, o):
    """Name -> list of steps; a step is a list of commands that run at the same time, each a list of piped programs."""
    one = lambda *steps: [[[s]] for s in steps]
    pipe = lambda *parts: [[list(parts)]]
    kind, _, rest = job.partition(" ")
    if kind == "mp4":
        if rest == "list":
            fields = "packet=stream_index,pts,dts,duration,size,pos,flags"
            return ["long.mp4"], {"bbmp4": one(f"{b}/bbmp4 probe {m}/long.mp4 --packets"),
                                  "ffprobe": one(f"ffprobe -v error -show_entries {fields} -of compact {m}/long.mp4")}
        if rest == "join":
            parts = [f"part{i}.mp4" for i in range(10)]
            return parts, {"bbmp4": one(f"{b}/bbmp4 join {' '.join(m + '/' + p for p in parts)} -o {o}/x.mp4"),
                           "ffmpeg concat": one(f"{FF} -f concat -safe 0 -i {m}/parts.txt -c copy {o}/x.mp4")}
        if rest == "pack":
            return ["big.mp4"], {"bbmp4": one(f"{b}/bbmp4 pack {m}/big.mp4 -o {o}/x.mp4"),
                                 "ffmpeg +faststart": one(f"{FF} -i {m}/big.mp4 -c copy -movflags +faststart {o}/x.mp4")}
    if kind == "mkv":
        src = f"{m}/{rest}.mkv"
        return [f"{rest}.mkv"], {"bbmkv": one(f"{b}/bbmkv mp4 {src} -o {o}/x.mp4"),
                                 "ffmpeg": one(f"{FF} -i {src} -c copy {o}/x.mp4"),
                                 "ffmpeg small probe": one(f"{FF} -probesize 32 -i {src} -c copy {o}/x.mp4")}
    if kind == "hls":
        cut = f"-c copy -f segment -segment_time 6 -segment_list {o}/index.m3u8 -segment_format"
        if rest == "ts":
            return ["big.mp4"], {"bbhls": one(f"{b}/bbhls make {m}/big.mp4 --seconds 6 --ts -o {o}"),
                                 "bbhls 1 thread": one(f"BLOOD_THREADS=1 {b}/bbhls make {m}/big.mp4 --seconds 6 --ts -o {o}"),
                                 "ffmpeg -f segment": one(f"{FF} -i {m}/big.mp4 {cut} mpegts {o}/s%05d.ts"),
                                 "ffmpeg -f hls": one(f"{FF} -i {m}/big.mp4 -c copy -f hls -hls_time 6 -hls_playlist_type vod {o}/index.m3u8")}
        if rest == "fmp4":
            return ["big.mp4"], {"bbhls": one(f"{b}/bbhls make {m}/big.mp4 --seconds 6 --fmp4 -o {o}"),
                                 "bbhls 1 thread": one(f"BLOOD_THREADS=1 {b}/bbhls make {m}/big.mp4 --seconds 6 --fmp4 -o {o}"),
                                 "ffmpeg -f segment": one(f"{FF} -i {m}/big.mp4 {cut} mp4 -segment_format_options movflags=+frag_keyframe+empty_moov+default_base_moof {o}/s%05d.mp4"),
                                 "ffmpeg -f hls": one(f"{FF} -i {m}/big.mp4 -c copy -f hls -hls_time 6 -hls_playlist_type vod -hls_segment_type fmp4 {o}/index.m3u8")}
        if rest == "mp4":
            return ["big.ts"], {"bbhls": one(f"{b}/bbhls mp4 {m}/big.ts -o {o}/x.mp4"),
                                "bbhls 1 thread": one(f"BLOOD_THREADS=1 {b}/bbhls mp4 {m}/big.ts -o {o}/x.mp4"),
                                "ffmpeg": one(f"{FF} -i {m}/big.ts -c copy {o}/x.mp4"),
                                "ffmpeg large reads": one(f"{FF} -blocksize 1048576 -i {m}/big.ts -c copy {o}/x.mp4")}
    if kind == "loud":
        E = "-af ebur128=peak=true:framelog=quiet -f null -"
        half = lambda src: [[f"{FF} -i {src} -af ebur128=framelog=quiet -f null -"], [f"{FF} -i {src} -af aresample=192000,volumedetect -f null -"]]
        what, clip = rest.split()
        src = f"{m}/{clip}.wav"
        if what == "measure":
            return [f"{clip}.wav"], {"bbloud": one(f"{b}/bbloud measure {src}"), "bbloud 1 thread": one(f"{b}/bbloud measure --threads 1 {src}"),
                                     "ffmpeg ebur128": one(f"{FF} -i {src} {E}"), "ffmpeg in two halves": [half(src)]}
        if what == "level":
            chain, codec = tuned(m, clip)
            return [f"{clip}.wav"], {"bbloud": one(f"{b}/bbloud level --to -16 --peak -1.5 {src} -o {o}/x.wav"),
                                     "bbloud 1 thread": one(f"{b}/bbloud level --threads 1 --to -16 --peak -1.5 {src} -o {o}/x.wav"),
                                     "ffmpeg two halves, then write": [half(src)] + one(f"{FF} -i {src} -af {chain} -c:a {codec} {o}/x.wav")}
        if what == "aac":
            src = f"{m}/{clip}.m4a"
            dec, enc = f"-c:a aac_at -i {src}", f"-af volume=-7dB -c:a aac_at -b:a 160k {o}/x.m4a"
            meter = f"{b}/bbloud measure --rate 48000 --channels 2 --format f32 -"
            return [f"{clip}.m4a"], {
                "bbloud, Apple's AAC": pipe(f"{FF} {dec} -f f32le -", meter) + one(f"{FF} {dec} {enc}"),
                "ffmpeg, Apple's AAC": [half(src)] + one(f"{FF} {dec} {enc}"),
                "ffmpeg, its own AAC": [half(src)] + one(f"{FF} -i {src} -af volume=-7dB -c:a aac -b:a 160k {o}/x.m4a"),
                "bbloud, measuring only": pipe(f"{FF} -i {src} -f f32le -", meter),
                "ffmpeg, measuring only": [half(src)]}
    if kind == "mp3":
        if rest == "decode":
            src = f"{m}/hour.mp3"
            part = lambda n: [[[f"{FF} -threads 1 -ss {3600 * k // n} -t {3600 // n} -i {src} -c:a pcm_s16le {o}/p{k}.wav"] for k in range(n)]]
            return ["hour.mp3"], {"bbmp3": one(f"{b}/bbmp3 decode {src} -o {o}/x.wav"), "bbmp3 1 thread": one(f"{b}/bbmp3 decode --threads 1 {src} -o {o}/x.wav"),
                                  "ffmpeg": one(f"{FF} -i {src} {o}/x.wav"), "ffmpeg mp3_at": one(f"{FF} -c:a mp3_at -i {src} -c:a pcm_s16le {o}/x.wav"),
                                  "ffmpeg in 10 parts": part(10), "mpg123": one(f"mpg123 -q -w {o}/x.wav {src}")}
        if rest == "encode":
            src = f"{m}/ten.wav"
            return ["ten.wav"], {"bbmp3": one(f"{b}/bbmp3 encode {src} -o {o}/x.mp3"), "bbmp3 1 thread": one(f"{b}/bbmp3 encode --threads 1 {src} -o {o}/x.mp3"),
                                 "lame -b 128": one(f"lame --quiet -b 128 {src} {o}/x.mp3"), "lame -b 128 -q 7": one(f"lame --quiet -q 7 -b 128 {src} {o}/x.mp3"),
                                 "lame -b 128 -q 9": one(f"lame --quiet -q 9 -b 128 {src} {o}/x.mp3")}
    if kind == "gif":
        what, clip = rest.split()
        kinds = {"none": "=dither=none", "ordered": "=dither=bayer:bayer_scale=5", "diffusion": "=dither=atkinson"}
        pal = "split[a][b];[a]palettegen[p];[b][p]paletteuse"
        ours = f"{b}/bbgif make --size 640x360 --fps 12"
        if what == "raw":
            raw = f"{FF} -f rawvideo -pix_fmt rgb24 -s 640x360 -r 12 -i {m}/{clip}.rgb"
            c = {}
            for k, use in kinds.items():
                c["bbgif " + k] = one(f"{ours} --dither {k} --in {m}/{clip}.rgb -o {o}/x.gif")
                c["bbgif 1 thread " + k] = one(f"{ours} --dither {k} --threads 1 --in {m}/{clip}.rgb -o {o}/x.gif")
                c["ffmpeg " + k] = one(f"{raw} -filter_complex {pal}{use} {o}/x.gif")
            return [f"{clip}.rgb"], c
        if what == "job":
            # The decoder is the same on both sides: the chip, which also makes the pictures small, and ffmpeg's own on all cores.
            soft = f"{FF} -i {m}/{clip}.mp4", "fps=12,scale=640:360:flags=lanczos"
            half = f"{FF} -hwaccel videotoolbox -i {m}/{clip}.mp4", "fps=12,scale=640:360:flags=lanczos"
            chip = f"{FF} -hwaccel videotoolbox -hwaccel_output_format videotoolbox_vld -i {m}/{clip}.mp4", "fps=12,scale_vt=w=640:h=360,hwdownload,format=nv12"
            c = {}
            for name, (read, scale) in (("", soft), (", chip decodes", half), (", chip decodes and scales", chip)):
                c["bbgif" + name] = pipe(f"{read} -vf {scale} -f rawvideo -pix_fmt rgb24 -", f"{ours} --dither diffusion -o {o}/x.gif")
                c["ffmpeg" + name] = one(f"{read} -filter_complex {scale},format=rgb24,{pal}{kinds['diffusion']} {o}/x.gif")
            c["decoding only, chip decodes and scales"] = one(f"{chip[0]} -vf {chip[1]} -f rawvideo -pix_fmt rgb24 /dev/null")
            return [f"{clip}.mp4"], c
    if kind == "copy":
        # How long it takes to write the same bytes and do nothing else.
        src = f"{m}/{rest}"
        return [rest], {"dd": one(f"dd if={src} of={o}/x bs=1m")}
    if kind == "threads":
        run = {"loud-measure": ("music.wav", "bbloud measure {m}/music.wav"), "loud-level": ("music.wav", "bbloud level --to -16 --peak -1.5 {m}/music.wav -o {o}/x.wav"),
               "mp3-decode": ("hour.mp3", "bbmp3 decode {m}/hour.mp3 -o {o}/x.wav"), "mp3-encode": ("ten.wav", "bbmp3 encode {m}/ten.wav -o {o}/x.mp3"),
               "gif": ("camera.rgb", "bbgif make --size 640x360 --fps 12 --dither diffusion --in {m}/camera.rgb -o {o}/x.gif"),
               "hls-ts": ("big.mp4", "bbhls make {m}/big.mp4 --seconds 6 --ts -o {o}"), "hls-mp4": ("big.ts", "bbhls mp4 {m}/big.ts -o {o}/x.mp4")}
        src, cmd = run[rest]
        return [src], {f"{n} threads": one(f"BLOOD_THREADS={n} {b}/" + cmd.format(m=m, o=o)) for n in (1, 2, 4, 6, 8, 10)}
    sys.exit("unknown job: " + job)


CLIPS = ["camera", "screen", "gradient", "still", "fractal"]
JOBS = (["copy big.mp4", "mp4 list", "mp4 join", "mp4 pack", "mkv big", "mkv film", "mkv long", "hls ts", "hls fmp4", "hls mp4"]
        + ["loud measure talk", "loud measure music", "loud level talk", "loud level music", "loud aac music", "mp3 decode", "mp3 encode"]
        + ["gif raw " + c for c in CLIPS] + ["gif job " + c for c in CLIPS]
        + ["threads " + t for t in ("loud-measure", "loud-level", "mp3-decode", "mp3-encode", "gif", "hls-ts", "hls-mp4")])

_tuned = {}


def tuned(m, clip):
    """ffmpeg's filters that bring a clip to -16 LUFS and -1.5 dBTP. Looking for them is not in any time."""
    if clip in _tuned: return _tuned[clip]
    codec = {"talk": "pcm_s16le", "music": "pcm_s24le"}[clip]

    def meter(path):
        e = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-nostdin", "-i", path, "-af",
                            "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], stderr=subprocess.PIPE, text=True, check=True).stderr
        e = e[e.rindex("Summary:"):]
        return float(e.split("I:")[1].split()[0]), float(e.split("Peak:")[1].split()[0])

    # One minute is enough: the hour repeats it.
    src, new = f"{m}/{clip}1.wav", f"{m}/tune.wav"
    i, peak = meter(src)
    gain, limit = -16 - i, -1.5
    chain = f"volume={gain:.2f}dB"
    if peak + gain > -1.5:
        for _ in range(12):
            chain = f"volume={gain:.2f}dB,alimiter=limit={10 ** (limit / 20):.5f}:level=0:latency=1"
            subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", "-i", src, "-af", chain, "-c:a", codec, new], check=True)
            i, peak = meter(new)
            if abs(i + 16) <= 0.15 and peak <= -1.45: break
            gain, limit = gain - 16 - i, limit - max(0, peak + 1.5)
        os.remove(new)
    print("ffmpeg filters for", clip, chain, "gives", i, peak, flush=True)
    _tuned[clip] = chain, codec
    return _tuned[clip]


def start(cmd, stdin, stdout):
    env, words = dict(os.environ), cmd.split()
    while "=" in words[0]:
        k, v = words.pop(0).split("=")
        env[k] = v
    words[0] = {"ffmpeg": FFMPEG, "ffprobe": FFPROBE}.get(words[0], words[0])
    return subprocess.Popen(words, stdin=stdin, stdout=stdout, stderr=MUTE, env=env)


def timed(steps):
    cpu = peak = 0
    t = time.monotonic()
    for step in steps:
        ps, together = [], 0
        for parts in step:
            before = MUTE
            for i, cmd in enumerate(parts):
                last = i == len(parts) - 1
                p = start(cmd, before, MUTE if last else subprocess.PIPE)
                if before is not MUTE: before.close()
                before = p.stdout
                ps.append((p, cmd))
        for p, cmd in ps:
            _, status, use = os.wait4(p.pid, 0)
            p.returncode = os.waitstatus_to_exitcode(status)
            if p.returncode: sys.exit(f"exit {p.returncode}: {cmd}")
            cpu += use.ru_utime + use.ru_stime
            together += use.ru_maxrss  # bytes on macOS
        peak = max(peak, together)
    return time.monotonic() - t, cpu, peak / 1e6


def warm(paths):
    for p in paths:
        with open(p, "rb", buffering=0) as f:
            while f.read(1 << 24): pass


def quiet():
    waited = 0
    while os.getloadavg()[0] >= 3 and waited < 600:
        time.sleep(10)
        waited += 10
    return waited


def battery():
    said = subprocess.run(["pmset", "-g", "batt"], stdout=subprocess.PIPE, text=True).stdout
    return ("battery " if "Battery Power" in said else "mains ") + said.split("\t")[1].split(";")[0]


def main():
    *names, m, b, result = sys.argv[1:]
    if not names: sys.exit(__doc__)
    m, b = os.path.abspath(m), os.path.abspath(b)
    o = m + "/out"
    jobs = [j for n in names for j in JOBS if j == n or j.split()[0] == n]
    for job in jobs:
        sources, c = commands(job, m, b, o)
        waited = quiet()
        power, runs, loads, size = battery(), {k: [] for k in c}, {k: [] for k in c}, {}
        order = list(c)
        for turn in range(6):
            at = turn % len(order)
            for k in order[at:] + order[:at]:
                shutil.rmtree(o, ignore_errors=True)
                os.mkdir(o)
                os.sync()
                warm(f"{m}/{s}" for s in sources)
                if job.split()[0] in ("copy", "mp4", "mkv", "hls") or "hls" in job: time.sleep(SETTLE)
                load = round(os.getloadavg()[0], 2)
                r = timed(c[k])
                size[k] = sum(e.stat().st_size for e in os.scandir(o))
                if turn:
                    runs[k].append(r)
                    loads[k].append(load)
        shutil.rmtree(o, ignore_errors=True)
        first = statistics.median(r[0] for r in runs[order[0]])
        with open(result, "a") as f:
            for k in order:
                walls = [round(r[0], 4) for r in runs[k]]
                row = dict(job=job, name=k, median=round(statistics.median(walls), 4), low=min(walls), high=max(walls), times_first=round(statistics.median(walls) / first, 2),
                           cpu=round(statistics.median(r[1] for r in runs[k]), 3), megabytes=round(max(r[2] for r in runs[k]), 1), out_bytes=size[k], walls=walls,
                           loads=loads[k], waited=waited, power=power, command=" ; ".join(" & ".join(" | ".join(p) for p in s) for s in c[k]).replace(m, "M").replace(b, "BIN"))
                f.write(json.dumps(row) + "\n")
                print("%-20s %-42s %7.3f s (%.3f to %.3f) %6.2f x  cpu %6.2f  %6.0f MB  load %.1f %s" % (
                    job, k, row["median"], row["low"], row["high"], row["times_first"], row["cpu"], row["megabytes"], max(loads[k]), power), flush=True)


main()
