#!/usr/bin/env python3
"""Better commands for ffmpeg than the usual ones: best.py SMEAR MEDIA [FFMPEG ...]. The usual command by smear against several of ffmpeg, in turns, median of 10 after one to warm up."""
import ffmpeg_reference
import os, shutil, statistics, subprocess, sys, tempfile, time

tool, media = sys.argv[1:3]
ffs = [ffmpeg_reference.verify("ffmpeg", path) for path in sys.argv[3:]] or [ffmpeg_reference.pair()[0]]
Q = "-v error -nostdin -y"
QUICK = "-probesize 100k -analyzeduration 0"
JOBS = [
    ("copy MP4", "-y -i film.mp4 -c copy o.mp4", [f"{Q} -i film.mp4 -c copy o.mp4", f"{Q} {QUICK} -i film.mp4 -map 0 -c copy o.mp4"]),
    ("sound to 16 kHz mono", "-y -i film.mp4 -ar 16000 -ac 1 -c:a pcm_s16le o.wav", [f"{Q} {QUICK} -i film.mp4 -vn -ar 16000 -ac 1 o.wav", f"{Q} {QUICK} -i film.mp4 -vn -af pan=mono|c0=0.5*c0+0.5*c1,aresample=16000 o.wav"]),
    ("WAV to AAC, 128k", "-y -i song.wav -c:a aac -b:a 128k o.m4a", [f"{Q} -i song.wav -c:a aac -aac_coder fast -b:a 128k o.m4a"]),
    ("one JPEG", "-y -ss 5 -i film.mp4 -frames:v 1 -q:v 2 o.jpg", [f"{Q} -ss 5 {QUICK} -i film.mp4 -map 0:v -frames:v 1 -q:v 2 o.jpg", f"{Q} -threads 1 -ss 5 {QUICK} -i film.mp4 -map 0:v -frames:v 1 -q:v 2 o.jpg"]),
    ("a PNG each second", "-y -i film.mp4 -vf fps=1 o%04d.png", [f"{Q} -i film.mp4 -an -vf fps=1 -pred none -compression_level 1 o%04d.png", f"{Q} -i film.mp4 -an -vf fps=1 -pred sub -compression_level 1 o%04d.png"]),
    ("a JPEG each second", "-y -i film.mp4 -vf fps=1 -q:v 2 o%04d.jpg", [f"{Q} -i film.mp4 -an -vf fps=1 -q:v 2 -huffman default o%04d.jpg"]),
    ("GIF", "-y -i short.mp4 -vf fps=10,scale=320:-1:flags=lanczos o.gif", [f"{Q} -i short.mp4 -an -vf fps=10,scale=320:-1:flags=fast_bilinear o.gif"]),
]
d = tempfile.mkdtemp(dir="/dev/shm")
for f in ("film.mp4", "song.wav", "short.mp4"):
    shutil.copy(os.path.join(media, f), d)
keep = set(os.listdir(d))


def once(t, words):
    for f in set(os.listdir(d)) - keep:
        os.remove(os.path.join(d, f))
    b = time.perf_counter()
    subprocess.run([t, *words.split()], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return time.perf_counter() - b


for name, ours, theirs in JOBS:
    if os.environ.get("ONLY", name) != name:
        continue
    rows = [(tool, ours)] + [(f, w) for f in ffs for w in [ours, *theirs]]
    times = [[] for _ in rows]
    for i in range(11):
        for k, r in enumerate(rows):
            t = once(*r)
            if i:
                times[k].append(t)
    m = [statistics.median(t) for t in times]
    print(f"{name}: smear {m[0]:.3f} s ({min(times[0]):.3f} to {max(times[0]):.3f})", flush=True)
    for r, t, x in list(zip(rows, times, m))[1:]:
        print(f"   {x / m[0]:6.2f} times as long: {x:.3f} s ({min(t):.3f} to {max(t):.3f})  {'static 8.1' if 'usr/bin' not in r[0] else '6.1.1'}  {r[1]}", flush=True)
shutil.rmtree(d)
