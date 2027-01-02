#!/usr/bin/env python3
"""Check and time native implementations of the remaining everyday cases. See compat_check.md."""
import argparse
import ffmpeg_reference
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
from statistics import median
import subprocess
import tempfile
import time


CASES = (6, 16, 17, 18, 23, 24, 27, 29, 30, 33, 43, *range(49, 61))
ENGINES = ("ffmpeg", "smear")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}


def cases(text):
    selected = set()
    for part in text.split(","):
        bounds = [int(v) for v in part.split("-", 1)]
        lo, hi = bounds[0], bounds[-1]
        if not 1 <= lo <= hi <= 60:
            raise ValueError(part)
        selected.update(range(lo, hi + 1))
    if not selected.issubset(CASES):
        raise argparse.ArgumentTypeError(f"choose cases from {CASES}")
    return sorted(selected)


def executable(name):
    path = shutil.which(name)
    if not path:
        raise argparse.ArgumentTypeError(f"cannot execute {name}")
    return os.path.abspath(path)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def output(cmd, cwd=None):
    proc = subprocess.run(cmd, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=300, text=True, errors="replace")
    check(proc.returncode == 0, proc.stderr[-1200:])
    return proc


def decode(args, *words):
    return output([args.ffmpeg, "-hide_banner", "-nostats", "-xerror", *words,
                   "-f", "null", "-"], args.media).stderr


def levels(log, name):
    return [float(v) for v in re.findall(rf"\] {name} level dB: (\S+)", log)]


def audio(args, path, channels, loudnorm):
    filters = ("aformat=sample_fmts=flt,astats=measure_perchannel=RMS_level+Peak_level:"
               "measure_overall=Number_of_samples+Number_of_NaNs+Number_of_Infs")
    if loudnorm:
        filters += ",loudnorm=print_format=json"
    log = decode(args, "-i", path, "-vn", "-af", filters)
    counts = dict(re.findall(r"\] Number of (samples|NaNs|Infs): (\S+)", log))
    samples = int(counts["samples"])
    peak, rms = levels(log, "Peak"), levels(log, "RMS")
    check(samples > 0 and len(peak) == len(rms) == channels, "incomplete audio")
    check(float(counts["NaNs"]) == float(counts["Infs"]) == 0, "nonfinite samples")
    check(all(-100 < r <= p <= 3 for p, r in zip(peak, rms)), "silent or out-of-range audio")
    stats = dict(samples=samples, peak_db=peak, rms_db=rms)
    if loudnorm:
        loud = json.loads(log[log.rindex("{"):log.rindex("}") + 1])
        stats.update(lufs=float(loud["input_i"]), dbtp=float(loud["input_tp"]))
        check(math.isfinite(stats["lufs"]) and math.isfinite(stats["dbtp"]), "invalid loudness")
    return stats


def packets(args, path, kind):
    fields = "packet=size" if kind == "mp3" else "packet=data_hash"
    select = "v" if kind == "video" else "a"
    cmd = [args.ffprobe, "-v", "error", "-select_streams", select, "-show_packets",
           "-show_entries", fields, "-of", "json"]
    if kind != "mp3":
        cmd += ["-show_data_hash", "sha256"]
    data = json.loads(output([*cmd, path]).stdout)["packets"]
    check(data, "no packets")
    if kind == "mp3":
        sizes = [int(p["size"]) for p in data]
        return [min(sizes), max(sizes)]
    return hashlib.sha256("".join(p["data_hash"] for p in data).encode()).hexdigest()


def video(args, words, path, pixel_format):
    # Apply the original filter(s) to the input(s) without encoding. Compare frame n to
    # frame n on a common timebase. Frame count and playback rate are checked separately.
    last = max(i for i, w in enumerate(words) if w == "-i")
    inputs = words[1:last + 2]  # strip -y, keep -framerate
    source = "[0:v]"
    if "-vf" in words:
        source += words[words.index("-vf") + 1] + ","
    if "-filter_complex" in words:
        source += "[1:v]" + words[words.index("-filter_complex") + 1] + ","
    align = f"format={pixel_format},settb=1/25,setpts=N"
    graph = (f"{source}{align}[ref];[{inputs.count('-i')}:v]{align}[test];"
             "[test][ref]ssim=shortest=1")
    log = decode(args, *inputs, "-i", path, "-filter_complex", graph, "-an",
                 "-fps_mode", "passthrough", "-progress", "pipe:2")
    score = re.search(r"SSIM .* All:([0-9.]+)", log)
    frames = re.findall(r"^frame=(\d+)$", log, re.M)
    check(score and frames, "missing SSIM or frame count")
    return dict(ssim=float(score[1]), compared_frames=int(frames[-1]))


def inspect_media(args, case, words, path):
    fields = "codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,channels,channel_layout,sample_rate"
    count = [] if path.suffix in (".mp3", ".opus", ".wav") else ["-count_frames"]
    if count:
        fields += ",nb_read_frames"
    if case == 60:
        fields += ",profile:stream_tags=language"
    streams = json.loads(output([args.ffprobe, "-v", "error", *count, "-show_entries", "stream=" + fields,
                                 "-of", "json", path]).stdout)["streams"]
    check(streams, "no streams")
    metrics = dict(streams=streams, bytes=path.stat().st_size)
    for stream in streams:
        if case == 60:
            # ffprobe may omit an undetermined language on a QuickTime track.
            stream["language"] = stream.pop("tags", {}).get("language", "und")
        if stream["codec_type"] == "audio":
            stream.pop("nb_read_frames", None)
            metrics.update(audio(args, path, stream["channels"], case == 33))
            if stream["codec_name"] == "mp3":
                metrics["packet_bytes"] = packets(args, path, "mp3")
            if "copy" in words:
                metrics["audio_packets"] = packets(args, path, "audio")
        elif stream["codec_type"] == "video":
            pixel_format = "yuv422p10le" if case == 60 else "yuv420p"
            metrics.update(video(args, words, path, pixel_format))
            check(metrics["compared_frames"] == int(stream["nb_read_frames"]) > 0, "incomplete video")
            if case == 6:
                metrics["video_packets"] = packets(args, path, "video")
    return metrics


def compare(args, case, ref, test, paths):
    check(ref["streams"] == test["streams"], "stream layout differs")
    check(ref.get("samples") == test.get("samples"), "decoded samples per channel differ")
    for key in ("audio_packets", "video_packets"):
        check(ref.get(key) == test.get(key), f"copied {key} differ")
    if "packet_bytes" in ref:
        # At 44.1 kHz, constant-rate frames may have one padding byte.
        lo, hi = test["packet_bytes"]
        if case == 18:
            check(hi - lo > 1, "no variable MP3 bitrate observed")
        else:
            check(hi - lo <= 1 and abs(lo - ref["packet_bytes"][0]) <= 1, "MP3 bitrate differs")
    if "ssim" in ref:
        check(test["ssim"] >= max(0.8, ref["ssim"] - 0.03), "low SSIM vs filtered source")
    if "samples" in ref:
        # Compare decoded waveforms, including sign and alignment. The residual may be exactly zero.
        graph = ("[1:a]volume=-1[neg];[0:a][neg]amix=normalize=0:duration=shortest,"
                 "astats=measure_perchannel=RMS_level:measure_overall=none")
        log = decode(args, "-i", paths[0], "-i", paths[1], "-filter_complex", graph, "-vn")
        residual = levels(log, "RMS")
        check(len(residual) == len(ref["rms_db"]), "missing residual")
        snr = [r - d for r, d in zip(ref["rms_db"], residual)]
        check(all(x >= 6 for x in snr), f"low audio SNR vs FFmpeg {snr}")
        test["snr_db"] = [x if math.isfinite(x) else "inf" for x in snr]
    if case == 33:
        check(abs(ref["lufs"] - test["lufs"]) <= 0.5 and test["dbtp"] <= -1.4, "loudnorm mismatch")


class Delegated(Exception):
    pass


def run(args, engine, words, work, target):
    env = ENV
    if engine == "smear":
        env = dict(ENV, SMEAR_SAY="1")
        if args.installed:
            env["SMEAR_FFMPEG"] = args.ffmpeg
        else:
            env["PATH"] = str(work / "empty")
        if args.ours:
            env["SMEAR_USE"] = "ours"
    command = [getattr(args, engine), *words]
    start = time.perf_counter()
    proc = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
    ms = (time.perf_counter() - start) * 1000
    log = proc.stderr.decode(errors="replace")
    trace = None
    if engine == "smear":
        if proc.returncode == 127 or "smear: ffmpeg does it" in log:
            reason = next((s for s in log.splitlines() if s.startswith("smear: ")), log[-600:])
            raise Delegated(reason)
        trace = next((s for s in log.splitlines() if s.startswith("smear: done by smear:")), None)
        check(trace, f"unconfirmed route: {log[-600:]}")
    check(proc.returncode == 0, f"{engine} exited {proc.returncode}: {log[-1000:]}")
    made = work / words[-1]
    check(made.is_file() and made.stat().st_size > 0, f"{engine} missing output")
    made.rename(target)
    return round(ms, 4), trace


def benchmark(args, case, row, work):
    words = shlex.split(row["command"])
    (work / "empty").mkdir()
    for path in args.media.iterdir():
        if path.name in words[:-1] or (case == 58 and path.name == "words.srt") or (
                case == 59 and path.match("img????.png")):
            (work / path.name).symlink_to(path)
    samples = row["ms"] = {e: [] for e in ENGINES}
    files = {}
    for i in range(-1, args.runs):
        for e in reversed(ENGINES) if i > 0 and i % 2 else ENGINES:
            row["status"] = e + "_error"
            path = work / f"{e}-{i}-{words[-1]}"
            ms, trace = run(args, e, words, work, path)
            if trace:
                row["trace"] = trace
            files[e, i] = path
            if i >= 0:
                samples[e].append(ms)
    # Decode every distinct output, including warmups. Do no validation work between timed runs.
    row["status"] = "mismatch"
    seen = {}
    for i in range(-1, args.runs):
        paths = tuple(files[e, i] for e in ENGINES)
        hashes = tuple(sha256(p) for p in paths)
        if hashes in seen:
            continue
        metrics = row["metrics"] = {}
        for e, path, digest in zip(ENGINES, paths, hashes):
            metrics[e] = dict(sha256=digest, **inspect_media(args, case, words, path))
        compare(args, case, metrics["ffmpeg"], metrics["smear"], paths)
        seen[hashes] = metrics
    row["variants"] = len(seen)
    if len(seen) > 1:
        row["other_metrics"] = list(seen.values())[:-1]
    if args.runs:
        times = row["median_ms"] = {e: median(samples[e]) for e in ENGINES}
        row["ratio"] = times["ffmpeg"] / times["smear"]
    row["status"] = "pass"


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smear", type=executable)
    parser.add_argument("media", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--cases", type=cases, default=CASES)
    parser.add_argument("--ours", action="store_true")
    parser.add_argument("--installed", action="store_true", help="allow smear to find the reference FFmpeg")
    parser.add_argument("--runs", type=int, default=4, help="even runs per engine, 0 for validation only")
    ffmpeg_reference.arguments(parser)
    args = ffmpeg_reference.checked(parser)
    args.media = args.media.resolve()
    if not args.media.is_dir() or args.runs < 0 or args.runs % 2:
        parser.error("provide a media directory and a nonnegative even --runs")
    if os.path.samefile(args.smear, args.ffmpeg):
        parser.error("use --ffmpeg to select the real reference executable")
    lines = Path(__file__).with_name("everyday.txt").read_text().splitlines()
    cmds = [s.split(" | ", 1)[1] for s in lines if s.strip() and not s.startswith("#")]
    rows = {}
    report = dict(smear=args.smear, smear_sha256=sha256(Path(args.smear)), media=str(args.media),
                  ffmpeg=args.ffmpeg, ffprobe=args.ffprobe, ours=args.ours, installed=args.installed, runs=args.runs,
                  version=output([args.ffmpeg, "-version"]).stdout.splitlines()[0], rows=rows)
    for case in args.cases:
        row = rows[str(case)] = dict(command=cmds[case - 1], status="error")
        try:
            with tempfile.TemporaryDirectory(dir=args.report.parent) as folder:
                benchmark(args, case, row, Path(folder).resolve())
        except Delegated as exc:
            row.update(status="fallback", error=str(exc))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row["error"] = str(exc)
        args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        detail = f"{row['ratio']:.2f}x" if "ratio" in row else row.get("error", "").strip()[-240:]
        print(case, row["status"], detail, flush=True)
    return int(any(r["status"] != "pass" for r in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
