#!/usr/bin/env python3
"""The extra time when ffmpeg does the job: extra.py SMEAR MEDIA LONG [--runs N]

For each command /bin/true stands for ffmpeg, so what is left is the time that smear takes to decide, against /bin/true alone. The commands are of the kind that is refused late, after
the input was looked at. LONG has film.mp4 (2 hours) and song.mp3 (1 hour). In addition a whole command with ffmpeg itself, in turns.
"""
import ffmpeg_reference
import os, statistics, subprocess, sys, time

FF = ffmpeg_reference.pair()[0]
tool, media, long = sys.argv[1:4]
runs = int(sys.argv[5]) if len(sys.argv) > 5 else 21
S, L = os.path.join(media, ""), os.path.join(long, "")
CASES = [
    ["-version"],
    ["-y", "-i", S + "a.mp4", "-c:v", "libx264", "-crf", "23", "/tmp/o.mp4"],
    ["-y", "-i", S + "a.mp4", "/tmp/o.mp4"],
    ["-y", "-i", S + "a.mp3", "/tmp/o.mp3"],
    ["-y", "-i", L + "song.mp3", "/tmp/o.mp3"],
    ["-y", "-i", L + "song.mp3", "-b:a", "64k", "/tmp/o.m4a"],
    ["-y", "-i", L + "song.mp3", "-ac", "1", "-c:a", "pcm_f32le", "/tmp/o.wav"],
    ["-y", "-i", L + "film.mp4", "/tmp/o.mp4"],
    ["-y", "-i", L + "film.mp4", "-ac", "6", "/tmp/o.wav"],
    ["-y", "-i", L + "film.mp4", "-c", "copy", "-shortest", "/tmp/o.mp4"],
    ["-y", "-i", L + "film.mp4", "-vf", "fps=1", "/tmp/o%d.jpg"],
    ["-y", "-i", L + "film.mp4", "-c", "copy", "/tmp/o.mkv"],
]


def once(words, env):
    t = time.perf_counter()
    subprocess.run(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    return (time.perf_counter() - t) * 1000


env = {**os.environ, "SMEAR_FFMPEG": "/bin/true"}
worst = 0
for c in CASES:
    x, y = [], []
    for _ in range(runs + 1):
        x.append(once([tool, *c], env))
        y.append(once(["/bin/true", *c], env))
    x, y = x[1:], y[1:]
    d = statistics.median(x) - statistics.median(y)
    worst = max(worst, d)
    who = subprocess.run([tool, *c], env={**env, "SMEAR_SAY": "1"}, capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr.strip().split("\n")[-1]
    print(f"{d:6.2f} ms ({min(x):.2f} to {max(x):.2f}, /bin/true {statistics.median(y):.2f})  {' '.join(os.path.basename(w) if '/' in w else w for w in c)}  -> {who.removeprefix('smear: ')[:102]}")
print(f"worst {worst:.2f} ms")
x, y = [], []
for _ in range(runs + 1):
    x.append(once([tool, "-version"], {**os.environ, "SMEAR_FFMPEG": FF}))
    y.append(once([FF, "-version"], os.environ))
print(f"with ffmpeg itself, -version: {statistics.median(x[1:]) - statistics.median(y[1:]):.2f} ms more ({statistics.median(x[1:]):.1f} against {statistics.median(y[1:]):.1f})")
