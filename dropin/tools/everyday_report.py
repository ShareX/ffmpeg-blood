#!/usr/bin/env python3
"""Collect default-policy timings, output checks and separate routing probes for the 60 commands."""
import argparse
import ffmpeg_reference
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import compat_check

HERE = Path(__file__).resolve().parent
STEPS = ("installed", "timing", "compare", "checked", "standalone", "preferred")
TOOLS = ("everyday.txt", "named.txt", "everyday.py", "compare.py", "compat_check.py",
         "media.py", "format_matrix.py", "everyday_report.py", "ffmpeg_reference.py")


def commands():
    return [line for line in (HERE / "everyday.txt").read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def fingerprint(files):
    entries = [(p.name, compat_check.sha256(p)) for p in sorted(files)]
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def snapshot(args):
    """Reject resumes that mix different programs, inputs, harnesses or trial counts."""
    if os.path.samefile(args.smear, args.ffmpeg):
        raise ValueError("provide a separate FFmpeg reference")
    return dict(policy="installed", runs=args.runs, ffmpeg_version=ffmpeg_reference.VERSION,
                binary=compat_check.sha256(Path(args.smear)), reference=compat_check.sha256(Path(args.ffmpeg)),
                probe=compat_check.sha256(Path(args.ffprobe)), tools=fingerprint(HERE / f for f in TOOLS),
                fixtures=fingerprint(p for p in args.media.iterdir() if p.is_file()),
                source=compat_check.sha256(args.media / "short.mp4"))


def native_cases(lines, installed):
    if len(lines) != len(installed):
        raise ValueError("incomplete default route check")
    native = []
    for i, (line, row) in enumerate(zip(lines, installed), 1):
        if (line.split(" | ", 1)[1] != row["command"] or row["exit"] != 0
                or type(row["ours"]) is not bool or not row["who"].startswith(
                    "smear: done by smear:" if row["ours"] else "smear: ffmpeg does it")):
            raise ValueError(f"unverified default route for command {i}")
        if row["ours"]:
            native.append(i)
    return native


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("smear", type=compat_check.executable)
    p.add_argument("media", type=Path)
    p.add_argument("out", type=Path)
    ffmpeg_reference.arguments(p)
    p.add_argument("--runs", type=int, default=6)
    p.add_argument("--resume", action="store_true", help="skip complete steps for the same build and inputs")
    p.add_argument("--steps", nargs="+", choices=STEPS, default=STEPS)
    a = ffmpeg_reference.checked(p)
    if not a.media.is_dir() or a.runs < 2 or a.runs % 2:
        p.error("supply an input directory and an even, positive run count")
    a.out.mkdir(parents=True, exist_ok=True)
    manifest = a.out / "run.json"
    meta = snapshot(a)
    if manifest.exists():
        if json.loads(manifest.read_text()) != meta:
            p.error("the build, tools, fixtures or trial count changed. Use a new output directory.")
    else:
        if any((a.out / (s + ".json")).exists() for s in STEPS):
            p.error("unidentified results in output directory")
        manifest.write_text(json.dumps(meta, indent=2) + "\n")
    env = dict(compat_check.ENV, FFMPEG=a.ffmpeg, FFPROBE=a.ffprobe)
    lines = commands()
    runs = ["--runs", str(a.runs)]
    inputs = [a.smear, a.media.resolve()]
    failed = []
    for step in STEPS:
        if step not in a.steps:
            continue
        out = a.out / (step + ".json")
        if out.exists():
            if not a.resume:
                p.error(f"{out.name} exists. Use --resume or choose a new directory.")
            continue
        print(f"\n=== {step} ===", flush=True)
        # A partial file must never be mistaken for a completed step.
        pending = out.with_suffix(".pending")
        pending.unlink(missing_ok=True)
        if step in ("timing", "compare", "checked"):
            route = a.out / "installed.json"
            if not route.exists():
                p.error("run the installed route check first")
            active = native_cases(lines, json.loads(route.read_text()))
            checked = [i for i in active if i in compat_check.CASES]
            other = [lines[i - 1] for i in active if i not in compat_check.CASES]
        if step == "checked":
            cmd = [HERE / "compat_check.py", *inputs, pending, *runs, "--ffmpeg", a.ffmpeg,
                   "--ffprobe", a.ffprobe, "--installed", "--cases", ",".join(map(str, checked))]
        elif step == "compare":
            subset = a.out / "other.txt"
            subset.write_text("\n".join(other) + "\n")
            cmd = [HERE / "compare.py", *inputs, subset, "--silent", "--jobs", "2", "--json", pending]
        elif step == "timing":
            pattern = "^(" + "|".join(map(re.escape, other)) + ")$"
            cmd = [HERE / "everyday.py", "time", *inputs, pending, *runs, "--only", pattern, "--installed"]
        else:
            flag = "--standalone" if step == "standalone" else "--installed"
            cmd = [HERE / "everyday.py", "share", *inputs, pending, flag]
        probe = dict(env, SMEAR_USE="ours") if step == "preferred" else env
        result = subprocess.run([sys.executable, *cmd], env=probe)
        if not pending.exists():
            raise SystemExit(f"{step} failed to produce a report")
        data = json.loads(pending.read_text())
        if step == "checked":
            rows = data["rows"]
            valid = (set(rows) == set(map(str, checked))
                     and all(v["status"] in ("pass", "mismatch") for v in rows.values()))
        elif step == "compare":
            valid = len(data) == len(other) and all(r["ours"] and not r["status"] for r in data)
        elif step == "timing":
            valid = len(data) == len(other) and all(r["ours"] and not r["exit"] for r in data)
        else:
            native_cases(lines, data)
            valid = True
        if not valid:
            raise SystemExit(f"invalid {step} result, inspect {pending}")
        os.replace(pending, out)
        if result.returncode:
            failed.append(step)
    if failed:
        raise SystemExit("Inspect differences in " + ", ".join(failed))


if __name__ == "__main__":
    main()
