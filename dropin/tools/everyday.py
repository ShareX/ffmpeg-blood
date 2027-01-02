#!/usr/bin/env python3
"""Runs the sixty commands of everyday.txt: everyday.py share|time SMEAR MEDIA OUT.json [--runs 10] [--only TEXT] [--level error]

share  who does each command; what ffmpeg would do is not done. Whether the results are the same: compare.py with the same list
time   both programs in turn, after one run to warm up: wall time, processor time and peak memory. Use /dev/shm where available and the system temporary directory otherwise. Remove old output between runs.
--standalone hides external FFmpeg from smear, including during timing. --installed runs actual fallbacks during the initial check.
--level puts `-v LEVEL` in front of each command: without it both programs describe input and output on standard error.
"""
import ffmpeg_reference
import argparse, json, os, re, shlex, shutil, statistics, subprocess, sys, tempfile, time

p = argparse.ArgumentParser()
p.add_argument("what", choices=("share", "time")); p.add_argument("tool"); p.add_argument("media"); p.add_argument("out")
p.add_argument("--runs", type=int, default=10); p.add_argument("--only", default=""); p.add_argument("--level", default="")
mode = p.add_mutually_exclusive_group()
mode.add_argument("--standalone", action="store_true")
mode.add_argument("--installed", action="store_true")
a = p.parse_args()
if a.what == "time" and a.runs < 1:
    p.error("--runs must be positive")
FF = ffmpeg_reference.pair()[0] if a.what == "time" or a.installed else None
a.tool = os.path.abspath(a.tool if os.path.isfile(a.tool) else shutil.which(a.tool) or a.tool)
standin = shutil.which("true")
if not standin and not (a.standalone or a.installed):
    p.error("need the true executable for the fallback check")
here = os.path.dirname(os.path.abspath(__file__))
lines = [l.rstrip("\n").split(" | ") for l in open(os.path.join(here, "everyday.txt")) if l.strip() and not l.startswith("#")]
lines = [l for l in lines if re.search(a.only, " | ".join(l))]
scratch = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
workspace = tempfile.TemporaryDirectory(dir=scratch)
room = workspace.name
for f in os.listdir(a.media):
    shutil.copy(os.path.join(a.media, f), room)
before = set(os.listdir(room))


def run(tool, words, other=FF):
    for f in set(os.listdir(room)) - before:
        os.remove(os.path.join(room, f))
    env = dict(os.environ, SMEAR_SAY="1")
    if a.standalone and tool == a.tool:
        env.pop("SMEAR_FFMPEG", None)
        env["PATH"] = os.path.join(room, "no-executables")
    elif other:
        env["SMEAR_FFMPEG"] = other
    with tempfile.TemporaryFile(dir=scratch) as err:
        t = time.perf_counter()
        q = subprocess.Popen([tool, *words], cwd=room, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, env=env)
        _, status, use = os.wait4(q.pid, 0)
        q.returncode = os.waitstatus_to_exitcode(status)
        t = time.perf_counter() - t
        err.seek(0)
        said = [l for l in err.read().decode(errors="replace").splitlines() if l.startswith("smear: ")]
    unit = 1024 * 1024 if sys.platform == "darwin" else 1024
    return dict(wall=t, cpu=use.ru_utime + use.ru_stime, memory=use.ru_maxrss // unit, status=status), (said or ["?"])[-1]


rows = []
for kind, text in lines:
    words = [*(["-v", a.level] if a.level else []), *shlex.split(text)]
    # Native commands run once to warm up. The stand-in skips delegated commands.
    r, said = run(a.tool, words, FF if a.installed else standin)
    row = dict(kind=kind, command=text, ours=r["status"] == 0 and "done by smear" in said,
               who=said, exit=os.waitstatus_to_exitcode(r["status"]))
    if a.what == "time" and row["ours"]:
        warm, _ = run(FF, words)
        if r["status"] or warm["status"]:
            raise RuntimeError(f"Warmup failed for {text}: {r} {warm}")
        x, y = [], []
        for i in range(a.runs):
            order = [(a.tool, x), (FF, y)]
            for tool, samples in (reversed(order) if i % 2 else order):
                result, message = run(tool, words)
                if result["status"] or (tool == a.tool and "done by smear" not in message):
                    raise RuntimeError(f"Unexpected status or route for {tool} {text}: {result} {message}")
                samples.append(result)
        row.update(smear=x, ffmpeg=y)
        m = lambda v, k: statistics.median(z[k] for z in v)
        row["ratio"] = m(y, "wall") / m(x, "wall")
        print(f"{row['ratio']:6.2f}  {m(x, 'wall'):.3f} s ({min(z['wall'] for z in x):.3f} to {max(z['wall'] for z in x):.3f}), ffmpeg {m(y, 'wall'):.3f} ({min(z['wall'] for z in y):.3f} to {max(z['wall'] for z in y):.3f})  cpu {m(x, 'cpu'):.2f} {m(y, 'cpu'):.2f}  MiB {m(x, 'memory'):.0f} {m(y, 'memory'):.0f}  {text}", flush=True)
    elif a.what == "share":
        print("ours  " if row["ours"] else "ffmpeg", kind, "|", text, "" if row["ours"] else "-> " + said.removeprefix("smear: ")[:192], flush=True)
    rows.append(row)
workspace.cleanup()
n = sum(r["ours"] for r in rows)
kinds = {}
for r in rows:
    k = kinds.setdefault(r["kind"], [0, 0])
    k[0] += r["ours"]; k[1] += 1
print(f"{n} of {len(rows)} done by smear: " + ", ".join(f"{k} {x} of {y}" for k, (x, y) in kinds.items()))
if a.what == "time":
    v = sorted(r["ratio"] for r in rows if "ratio" in r)
    if v:
        print(f"times as fast: median {statistics.median(v):.2f}, {v[0]:.2f} to {v[-1]:.2f}")
json.dump(rows, open(a.out, "w"), indent=0)
