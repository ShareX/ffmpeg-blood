#!/usr/bin/env python3
"""Prepare and compare the short video sources listed in quality_sources.json.

The samples directory must contain the files named by the manifest, obtained
separately. Nothing is downloaded. The four filters need no sample files.
"""
import argparse
import ffmpeg_reference
import array
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from compat_check import ENV, executable, sha256

JOBS = {
    "H.264 medium": "-c:v libx264 -crf 23 -preset medium -c:a aac -b:a 128k out.mp4",
    "H.264 fast": "-c:v libx264 -crf 23 -preset fast -c:a aac -b:a 128k out.mp4",
    "HEVC": "-c:v libx265 -crf 28 -c:a copy out.mp4",
    "VP9": "-c:v libvpx-vp9 -crf 30 -b:v 0 out.webm",
    "ProRes HQ": "-c:v prores_ks -profile:v 3 -c:a pcm_s16le out.mov",
}
SOURCES = Path(__file__).with_name("quality_sources.json")


def run(cmd, env=ENV):
    proc = subprocess.run(cmd, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
    log = proc.stderr.decode(errors="replace")
    if proc.returncode:
        raise RuntimeError(log[-1500:])
    return proc.stdout, log


def prepare(a, item, clip):
    if item["filter"]:
        inputs = ["-f", "lavfi", "-i", item["filter"]]
    else:
        file = a.samples / item["name"]
        data = file.read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != item["git_blob"]:
            raise ValueError(f"unexpected sample data for {file.name}")
        w, h = item["raw_size"]
        inputs = (["-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", f"{w}x{h}", "-framerate", "30"]
                  if file.suffix == ".yuv" else ["-f", "h264", "-r", "30"])
        inputs += ["-i", file]
    w, h = item["width"], item["height"]
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "source.yuv"
        ff = [a.ffmpeg, "-nostdin", "-loglevel", "error", "-xerror"]
        run([*ff, *inputs, "-vf", f"scale={w}:{h}:flags=lanczos,format=yuv420p,setpts=N/(30*TB)",
             "-frames:v", "60", "-fps_mode", "passthrough", "-f", "rawvideo", raw])
        if raw.stat().st_size != item["used"] * w * h * 3 // 2:
            raise ValueError(f"unexpected frame count for {file if not item['filter'] else item['name']}")
        run([*ff, "-stream_loop", "-1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", f"{w}x{h}",
             "-framerate", "30", "-i", raw, "-f", "lavfi", "-i", "sine=frequency=875:sample_rate=48000:duration=2",
             "-ac", "2", "-c:a", "aac", "-b:a", "128k", "-t", "2", "-c:v", "libx264", "-threads:v", "4",
             "-crf", "18", "-preset", "veryfast", "-g", "60", clip])


def measure(a, source, path, item):
    fields = "stream=codec_name,codec_type,width,height,pix_fmt,avg_frame_rate,nb_read_frames,channels,sample_rate"
    raw, _ = run([a.ffprobe, "-v", "error", "-count_frames", "-show_entries", fields, "-of", "json", path])
    streams = json.loads(raw)["streams"]
    v, audio = streams
    if (v["codec_type"] != "video" or v["width"] != item["width"] or v["height"] != item["height"]
            or int(v["nb_read_frames"]) != 60 or Fraction(v["avg_frame_rate"]) != 30
            or audio["codec_type"] != "audio" or audio["channels"] != 2 or int(audio["sample_rate"]) != 48000):
        raise ValueError(streams)
    # Audio packets can be split at different boundaries in MOV. Compare decoded samples.
    audio.pop("nb_read_frames", None)
    sound, _ = run([a.ffmpeg, "-v", "error", "-xerror", "-i", path, "-vn", "-f", "s16le", "-"])
    if len(sound) != 96000 * 4:
        raise ValueError("unexpected stereo sample count")
    fmt = "yuv422p10le" if path.suffix == ".mov" else "yuv420p"
    norm = f"format={fmt},settb=1/30,setpts=N,split"
    graph = (f"[0:v]{norm}[r1][r2];[1:v]{norm}[d1][d2];[d1][r1]ssim[s];"
             "[d2]format=yuv420p[d];[r2]format=yuv420p[r];[d][r]libvmaf=n_threads=4[m]")
    _, log = run([a.ffmpeg, "-hide_banner", "-nostdin", "-xerror", "-i", source, "-i", path,
                  "-filter_complex", graph, "-map", "[s]", "-map", "[m]", "-an", "-f", "null", "-"])
    ssim = float(re.search(r"SSIM .* All:([.\d]+)", log)[1])
    vmaf = float(re.search(r"VMAF score: ([.\d]+)", log)[1])
    return dict(bytes=path.stat().st_size, ssim=ssim, vmaf=vmaf), streams, array.array("h", sound)


def compare(a, source, item, command):
    words = shlex.split(command)
    with tempfile.TemporaryDirectory() as tmp:
        native = dict(ENV, PATH=str(Path(tmp) / "empty"), SMEAR_SAY="1")
        results, streams, pcm = {}, {}, {}
        for k, tool, env in (("ff", a.ffmpeg, ENV), ("bb", a.smear, native)):
            output = Path(tmp) / (k + words[-1])
            _, log = run([tool, "-y", "-i", source, *words[:-1], output], env)
            if k == "bb" and "smear: done by smear:" not in log:
                raise ValueError(log[-1000:])
            results[k], streams[k], pcm[k] = measure(a, source, output, item)
        if streams["ff"] != streams["bb"]:
            raise ValueError(streams)
        mse = sum((x - y) ** 2 for x, y in zip(pcm["ff"], pcm["bb"])) / len(pcm["ff"])
        power = sum(x * x for x in pcm["ff"]) / len(pcm["ff"])
        if not power or mse > power / 10 ** 0.6:
            raise ValueError("poor audio match")
        results["pcmRms"] = round(math.sqrt(mse), 4)
        return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("smear", type=executable)
    p.add_argument("clips", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--samples", type=Path, help="prepare missing clips from local .264 and .yuv samples")
    ffmpeg_reference.arguments(p)
    p.add_argument("--allow-regenerated", action="store_true",
                   help="accept clips encoded by another FFmpeg build and record their actual hashes")
    a = ffmpeg_reference.checked(p)
    sources = json.loads(SOURCES.read_text())
    a.clips.mkdir(parents=True, exist_ok=True)
    if a.report.exists():
        p.error("choose a new report name")
    data = dict(binary=sha256(Path(a.smear)), ffmpeg_version=ffmpeg_reference.VERSION,
                reference=sha256(Path(a.ffmpeg)), probe=sha256(Path(a.ffprobe)),
                clips=[], jobs=JOBS, rows=[])
    for item in sources:
        clip = a.clips / item["clip"]
        if not clip.exists() and a.samples:
            prepare(a, item, clip)
        digest = sha256(clip)
        if digest != item["input_sha256"] and not a.allow_regenerated:
            raise ValueError(f"different input hash for {clip.name}")
        data["clips"].append(dict(name=clip.stem, w=item["width"], h=item["height"], sha256=digest, used=item["used"]))
        rows = []
        for key, command in JOBS.items():
            row = compare(a, clip, item, command)
            print(clip.name, key, row["bb"]["vmaf"], row["ff"]["vmaf"], flush=True)
            rows.append(row)
        data["rows"].append(rows)
        a.report.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
