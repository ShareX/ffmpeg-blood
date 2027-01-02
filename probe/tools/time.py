#!/usr/bin/env python3
"""Times this program against the quickest ffprobe command with the same output: time.py PROGRAM ROUNDS OUT.json NAME=FILE...

For ffprobe the command is also tried with less looking at the input; the quickest one whose output is the same counts. The runs take turns. Nothing else may run.
"""
import json, os, statistics, subprocess, sys, time
tool, rounds, out, files = sys.argv[1], int(sys.argv[2]), sys.argv[3], dict(x.split("=", 1) for x in sys.argv[4:])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../dropin/tools"))
import ffmpeg_reference
_, REAL = ffmpeg_reference.pair()
JOBS = [("length", "-show_entries format=duration -of csv=p=0"), ("streams and format", "-print_format json -show_format -show_streams"), ("size of the picture", "-select_streams v:0 -show_entries stream=width,height -of csv=s=x:p=0"),
        ("count packets", "-count_packets -select_streams v:0 -show_entries stream=nb_read_packets -of csv=p=0"), ("list packets", "-show_packets -of json"), ("times and marks", "-select_streams v:0 -show_entries packet=pts_time,flags -of csv=p=0")]
LESS = [[], ["-probesize", "32", "-analyzeduration", "0"], ["-nofind_stream_info"]]


def run(words):
    t = time.perf_counter()
    r = subprocess.run(words, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return time.perf_counter() - t, r.returncode, r.stdout


rows = []
for name, f in files.items():
    for job, words in JOBS:
        w = ["-v", "error", *words.split(), f]
        _, code, right = run([REAL, *w])
        _, mine, got = run([tool, *w])
        # What ffprobe does in the end is not timed.
        said = subprocess.run([tool, *w], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=dict(os.environ, SMEAR_SAY="1", SMEAR_FFPROBE=REAL)).stderr
        if b"done by smear" not in said: continue
        if mine or got != right: sys.exit(f"another output: {w}")
        ways = [[REAL, *x, *w] for x in LESS if run([REAL, *x, *w])[1:] == (code, right)]
        t = [[] for _ in range(1 + len(ways))]
        for _ in range(rounds):
            for i, x in enumerate([[tool, *w], *ways]): t[i].append(1000 * run(x)[0])
        best = min(t[1:], key=statistics.median)
        rows.append(dict(file=name, job=job, ours=t[0], theirs=best, way=" ".join(ways[t[1:].index(best)][1:-len(w)])))
        r = rows[-1]
        print(f"| {name}: {job} | {statistics.median(r['ours']):.1f} ({min(r['ours']):.1f} to {max(r['ours']):.1f}) | {statistics.median(best):.1f} ({min(best):.1f} to {max(best):.1f}) | {statistics.median(best) / statistics.median(r['ours']):.1f} | {('`' + r['way'] + '`') if r['way'] else ''} |", flush=True)
q = sorted(statistics.median(r["theirs"]) / statistics.median(r["ours"]) for r in rows)
print(f"{len(rows)} jobs, median {statistics.median(q):.1f}, lowest {q[0]:.1f}, highest {q[-1]:.1f}")
json.dump(rows, open(out, "w"))
