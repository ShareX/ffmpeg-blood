#!/usr/bin/env python3
"""Validate local results and export JSON or fill a supplied HTML template."""
import argparse
import csv
from datetime import date
from itertools import permutations
import json
import math
from pathlib import Path
import re

import clip_quality
import compat_check
import format_matrix
import ffmpeg_reference
from everyday_report import commands, native_cases

START = '<script type="application/json" id="measurements">\n'
END = "\n</script>"
ROUTES = ("standalone", "installed", "preferred")
# A route can be missing entirely or intentionally disabled by the installed
# policy. Keep the issue IDs beside the report, away from the timing recipes.
ISSUES = {
    1: "A15 A45",
    2: "I13 I33 I43",
    3: "I24 I25 I34 I35 I44 I45",
    4: "V32 V42 V52 V62",
    5: "V33 V43 V53",
    6: "V71 V72",
    7: "V34 V44 V54 V64",
    8: "V35 V45 V55 V65 V75",
    9: "V36 V46 V56 V66 V76",
    10: "V37 V47 V57 V67 V77",
    11: "16 17 18 23 24 27 29 A34 A64",
    12: "30 A17 A37 A47 A57 A67",
    13: "A66",
}
# Same order as everyday.txt. Keep the exact command in the report as well.
TITLES = """Copy MP4
MOV → MP4
Matroska → MP4
Matroska → fast-start MP4
MP4 → Matroska
Transport stream → MP4
Move MP4 index to front
Trim 10 s · input seek
Trim 10 s · output seek
Remove first 10 s
Concatenate MP4 files
Replace audio track
Remove audio
Extract M4A
Extract raw AAC
Extract MP3 · default
Extract MP3 · 192 kb/s
Extract MP3 · VBR q0
Export 44.1 kHz stereo WAV
Export 16 kHz mono WAV
MP3 → mono PCM pipe
MP3 → WAV
WAV → MP3
WAV → MP3 · 320 kb/s
WAV → FLAC
FLAC → WAV
FLAC → MP3 · 320 kb/s
WAV → AAC · 128 kb/s
M4A → MP3
WAV → Opus · 96 kb/s
Opus → WAV
Halve audio amplitude
Normalize to −16 LUFS
Measure volume
Grab a JPEG frame
Grab a JPEG frame · q2
Grab a PNG frame
PNG frames · 1 fps
JPEG frames · 1 fps
Every frame as PNG
PNG → JPEG
Resize JPEG to 800 px
PNG → WebP
WebP → PNG
GIF · Lanczos
GIF · custom palette
Segment MP4 for HLS
HLS → MP4
Transcode MOV to MP4
H.264 · fast + AAC
Scale to 720p
Scale to 480p · copy audio
HEVC · CRF 28
VP9 + Opus · WebM
Crop to 640 × 480
Overlay a PNG logo
Draw text
Burn in SRT subtitles
PNG sequence → H.264
ProRes 422 HQ + PCM""".splitlines()


def read(path):
    return json.loads(path.read_text())


def require(test, message):
    if not test:
        raise ValueError(message)


def index(rows, expected):
    by_command = {r["command"]: r for r in rows}
    require(len(by_command) == len(rows) and set(by_command) == set(expected), "missing, duplicate or stale command")
    return by_command


def safe_error(message):
    # Do not put local temporary paths in a document that can be shared.
    return re.sub(r"(?:/Users/|/home/|/tmp/|/var/|/private/|/content/|/dev/shm/)\S+", "[path]", message)[:450]


def host(directory, metadata, cases):
    data = {name: read(directory / (name + ".json")) for name in (*ROUTES, "checked", "compare", "timing")}
    run = read(directory / "run.json")
    checked = data["checked"]
    require(run.get("ffmpeg_version") == ffmpeg_reference.VERSION and
            checked["version"].split()[:3] == ["ffmpeg", "version", ffmpeg_reference.VERSION],
            "benchmarks must use the pinned FFmpeg release")
    runs = run["runs"]
    require(type(runs) is int and runs >= 2 and not runs % 2, "expected an even number of trials")
    require(run["policy"] == "installed" and checked["installed"] and not checked["ours"],
            "time the installed default policy")
    require(checked["runs"] == runs and checked["smear_sha256"] == run["binary"], "inconsistent suite build")
    for name in ("binary", "reference", "source", "fixtures", "probe", "tools"):
        require(re.fullmatch(r"[a-f0-9]{64}", run[name]), f"invalid {name} hash")
    all_commands = [c["command"] for c in cases]
    routes = [index(data[name], all_commands) for name in ROUTES]
    for name in ("standalone", "preferred"):
        native_cases(commands(), data[name])
    active = native_cases(commands(), data["installed"])
    timed = [c["command"] for c in cases if c["id"] in active and c["id"] not in compat_check.CASES]
    require(set(checked["rows"]) == {str(i) for i in active if i in compat_check.CASES}, "missing checked case")
    timing = index(data["timing"], timed)
    compare = index(data["compare"], timed)
    rows = []
    for c in cases:
        i, cmd = c["id"], c["command"]
        route = [r[cmd] for r in routes]
        out = dict(id=i, routes=[r["ours"] for r in route])
        if i not in active:
            rows.append(out)
            continue
        if i in compat_check.CASES:
            row = checked["rows"][str(i)]
            require(row["command"] == cmd and "done by smear" in row.get("trace", ""), f"unverified route for {i}")
            require(row["status"] in ("pass", "mismatch"), f"execution failure for {i}")
            if row["status"] == "pass":
                require(set(row["metrics"]) == {"smear", "ffmpeg"} and row["variants"] > 0,
                        f"missing output checks for {i}")
            out.update(bb=row["ms"]["smear"], ff=row["ms"]["ffmpeg"], metrics=row.get("metrics", {}),
                       variants=row.get("variants", 0), issues=[] if row["status"] == "pass" else [safe_error(row["error"])])
        else:
            row, check = timing[cmd], compare[cmd]
            require(row["ours"] and check["ours"] and row["exit"] == check["status"] == 0,
                    f"non-native or failed case {i}")
            for name, key in (("smear", "bb"), ("ffmpeg", "ff")):
                require(all(r["status"] == 0 for r in row[name]), f"timed invocation failed for {i}")
                out[key] = [round(r["wall"] * 1000, 4) for r in row[name]]
            out["issues"] = [safe_error(t) for t in check["unnamed"]]
            out["notes"] = [safe_error(t) for _, t in check["differences"] if t not in check["unnamed"]]
        check_times(out, runs, i)
        rows.append(out)
    machine = dict(**metadata, **run, version=checked["version"].split()[2], rows=rows)
    diagnostic = directory / "rounding.json"
    if diagnostic.exists():
        info = read(diagnostic)
        require(all(info[k] == run[k] for k in ("binary", "reference", "probe")), "rounding build changed")
        require(info["input"] == "song.mp3" and re.fullmatch(r"[a-f0-9]{64}", info["input_sha256"]),
                "unexpected rounding input")
        machine["rounding"] = info
    return machine


def check_times(row, runs, ident):
    for key in ("bb", "ff"):
        require(len(row[key]) == runs and all(type(t) in (int, float) and math.isfinite(t) and t > 0
                                              for t in row[key]), f"incomplete timing for {ident}")


def add_matrix(directory, machine, partial=False):
    path = directory / "matrix.json"
    machine["extra"] = {}
    if partial and not path.exists():
        return
    result = read(path)
    for name in ("binary", "reference", "source", "fixtures", "probe", "tools", "runs", "policy", "ffmpeg_version"):
        require(result[name] == machine[name], f"matrix and suite disagree on {name}")
    require(result["jobs"] == format_matrix.jobs(), "matrix settings have changed")
    require(set(result["rows"]) <= set(result["jobs"]), "unexpected matrix cell")
    require(partial or set(result["rows"]) == set(result["jobs"]), "incomplete conversion matrix")
    for ident, item in result["rows"].items():
        if "error" in item:
            require(partial, f"{ident} failed, inspect matrix.json before publishing")
            machine["extra"][ident] = dict(error=safe_error(item["error"]))
            continue
        require(item["route"] in ("native", "delegated"), f"unknown execution route for {ident}")
        if item["route"] == "delegated":
            require(type(item["optIn"]) is bool, f"missing native route check for {ident}")
            machine["extra"][ident] = dict(route="delegated", optIn=item["optIn"])
            continue
        check_times(item, machine["runs"], ident)
        row = {k: item[k] for k in ("route", "bb", "ff")}
        row["issues"] = [safe_error(t) for t in item["issues"]]
        if "metrics" in item:
            require(set(item["metrics"]) == {"smear", "ffmpeg"}, f"missing output on {ident}")
            row["metrics"] = item["metrics"]
        require(row["issues"] or row.get("metrics"), f"missing output check on {ident}")
        machine["extra"][ident] = row


def check_quality(quality, hosts):
    require(quality.get("ffmpeg_version") == ffmpeg_reference.VERSION,
            "quality checks must use the pinned FFmpeg release")
    require(quality["binary"] in {h["binary"] for h in hosts}, "quality run does not match any measured build")
    require(len(quality["rows"]) == len(quality["clips"]) == 20 and len(quality["jobs"]) == 5,
            "expected a complete 20-clip quality comparison")
    require(list(quality["jobs"].items()) == list(clip_quality.JOBS.items()), "quality settings changed")
    sources = read(clip_quality.SOURCES)
    require(len(sources) == len(quality["clips"]), "quality source list changed")
    for clip, source in zip(quality["clips"], sources):
        require(clip["name"] == Path(source["clip"]).stem and clip["used"] == source["used"]
                and clip["w"] == source["width"] and clip["h"] == source["height"]
                and re.fullmatch(r"[a-f0-9]{64}", clip["sha256"]), "unexpected quality clip")
    for row in quality["rows"]:
        require(len(row) == len(quality["jobs"]), "missing quality comparison")
        for score in row:
            for key in ("bb", "ff"):
                v = score[key]
                require(0 <= v["vmaf"] <= 100 and -1 <= v["ssim"] <= 1 and v["bytes"] > 0,
                        "invalid quality score")


def frame_trials(path, quality, hosts, revision):
    """Read the optional before/after trials for the same clips as the quality run."""
    current = revision[:7]
    version = next(h["version"] for h in hosts if h["binary"] == quality["binary"])
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        baseline = header[4].removeprefix("smear_").removesuffix("_ms")
        require(re.fullmatch("[0-9a-f]{7}", baseline) and baseline != current, "invalid baseline")
        require(header == ["case", "clip", "round", "execution_order", f"smear_{baseline}_ms",
                           f"smear_{current}_ms", f"ffmpeg_{version.replace('.', '_')}_ms"],
                "frame trial builds do not match")
        rows = list(reader)
    expected = {(str(i), c["name"]): [] for i in (38, 39, 45, 46) for c in quality["clips"]}
    orders = {" ".join(order) for order in permutations((baseline, current, "ffmpeg"))}
    for case, clip, number, order, *times in rows:
        group = expected[(case, clip)]
        require(int(number) == len(group) + 1, "out-of-order frame trials")
        require(len(times) == 3 and all(math.isfinite(float(t)) and float(t) > 0 for t in times),
                "invalid frame timing")
        group.append(order)
    require(all(len(seq) == 6 and set(seq) == orders for seq in expected.values()), "incomplete frame trials")
    return dict(baseline=baseline, fields=header, rows=rows)


def collect(folder, partial=False):
    meta = read(folder / "snapshot.json")
    date.fromisoformat(meta["date"])
    require(re.fullmatch(r"[a-f0-9]{40}", meta["revision"]), "expected the full measured revision")
    for h in meta["hosts"]:
        require(re.fullmatch(r"[a-z0-9_-]+", h["id"]), "invalid host directory")
    lines = commands()
    require(len(lines) == len(TITLES) == 60, "update titles for the current command list")
    cases = []
    for i, (line, name) in enumerate(zip(lines, TITLES), 1):
        kind, command = line.split(" | ", 1)
        group = "Media" if i <= 15 or i in (47, 48) else "Audio" if i <= 34 else "Images" if i <= 46 else "Video"
        cases.append(dict(id=i, name=name, kind=kind, group=group, command=command))
    hosts = [host(folder / h["id"], h, cases) for h in meta.pop("hosts")]
    require(len(hosts) == len({h["id"] for h in hosts}) > 0, "missing or duplicate host")
    for h in hosts:
        add_matrix(folder / h["id"], h, partial)
    require(len({h["tools"] for h in hosts}) == 1, "different harnesses across hosts")
    require(len({h["runs"] for h in hosts}) == 1, "different trial counts across hosts")
    quality = read(folder / "quality.json")
    check_quality(quality, hosts)
    trial_file = folder / "frame-trials.csv"
    if trial_file.exists():
        meta["frames"] = frame_trials(trial_file, quality, hosts, meta["revision"])
    issues = {ident: n for n, ids in ISSUES.items() for ident in ids.split()}
    require(len(issues) == sum(len(ids.split()) for ids in ISSUES.values()), "duplicate issue mapping")
    return dict(**meta, cases=cases, hosts=hosts, issues=issues, matrix=format_matrix.matrix(), quality=quality)


def render(page, data):
    require(page.count(START) == 1, "missing data element")
    before, body = page.split(START)
    _, after = body.split(END, 1)
    value = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    return before + START + value + END + after


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--template", type=Path, help="HTML with a measurements script element")
    args = parser.parse_args()
    data = collect(args.results)
    output = render(args.template.read_text(), data) if args.template else json.dumps(
        data, ensure_ascii=False, allow_nan=False, indent=2
    ) + "\n"
    args.output.write_text(output)
