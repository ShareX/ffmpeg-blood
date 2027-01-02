#!/usr/bin/env python3
"""Fill the conversion matrix from the everyday fixtures and the two actual CLIs."""
import argparse
import ffmpeg_reference
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

import compat_check as checks
from everyday_report import snapshot

# A positive ID refers to an identical measured command in everyday.txt.
# Other cells are exercised here. An unavailable pair has a specific reason.
VIDEO = [
    ("MP4", "mp4", [1, 5, 47, 0, 0, 54, 60]),
    ("MOV", "mov", [2]),
    ("MKV", "mkv", [3]),
    ("MPEG-TS", "ts", [6]),
    ("HLS", "m3u8", [48]),
    ("WebM", "webm", []),
    ("PNG sequence", "png", [0, 0, 0, 59]),
]
AUDIO = [
    ("MP4", "film.mp4", [14, 15, 19, 16]),
    ("WAV", "song.wav", [0, 0, 0, 23, 25, 28, 30]),
    ("MP3", "song.mp3", [0, 0, 22]),
    ("M4A", "song.m4a", [0, 0, 0, 29]),
    ("FLAC", "song.flac", [0, 0, 26, 27]),
    ("Opus", "voice.opus", [0, 0, 31]),
]
IMAGES = [
    ("MP4", "film.mp4", [35, 37, 0, 45, 46]),
    ("PNG", "photo.png", [41, 0, 43]),
    ("JPEG", "photo.jpg", [42]),
    ("WebP", "photo.webp", [0, 44]),
]
OUTPUTS = {
    "Video": ["MP4", "MKV", "HLS", "H.264 · MP4", "HEVC · MP4", "VP9 · WebM", "ProRes · MOV"],
    "Audio": ["M4A", "Raw AAC", "WAV", "MP3", "FLAC", "AAC · M4A", "Opus"],
    "Images": ["JPEG", "PNG", "WebP", "GIF", "GIF · palette"],
}
SOURCES = {"Video": VIDEO, "Audio": AUDIO, "Images": IMAGES}
HLS = "-c copy -f hls -hls_time 6 -hls_playlist_type vod out.m3u8"


def recipe(group, ext, j):
    if group == "Audio":
        if j < 2 and ext not in ("film.mp4", "song.m4a"):
            return dict(na="This input has no AAC stream to copy. Use the AAC encoding column.")
        dest = ("-vn -c:a copy out.m4a", "-vn -acodec copy out.aac", "out.wav", "out.mp3", "out.flac",
                "-c:a aac -b:a 128k out.m4a", "-c:a libopus -b:a 96k out.opus")[j]
        if ext == "film.mp4" and j >= 2:
            # Without -vn FFmpeg can try to store the video as FLAC cover art.
            dest = "-vn " + dest
        return dict(command=f"-y -i {ext} {dest}")
    if group == "Images":
        source = "-ss 5 -i film.mp4 -frames:v 1" if ext == "film.mp4" else f"-i {ext}"
        dest = ("out.jpg", "out.png", "out.webp", "out.gif",
                "-vf split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse out.gif")[j]
        return dict(command=f"-y {source} {dest}")
    png = ext == "png"
    if j == 2 and ext in ("png", "webm"):
        return dict(na="The MPEG-TS playlist in this test requires H.264 video. This stream cannot be copied into it.")
    stem = "film" if j < 3 and ext != "webm" else "short"
    source = "-framerate 30 -i img%04d.png" if png else f"-i {stem}.{ext}"
    audio = "-pix_fmt yuv420p" if png else "-c:a aac -b:a 128k"
    hevc = "-pix_fmt yuv420p" if png else "-c:a copy"
    dest = ("-c copy out.mp4", "-c copy out.mkv", HLS,
            f"-c:v libx264 -crf 23 -preset fast {audio} out.mp4",
            f"-c:v libx265 -crf 28 {hevc} out.mp4",
            "-c:v libvpx-vp9 -crf 30 -b:v 0 " + ("-pix_fmt yuv420p " if png else "") + "out.webm",
            "-c:v prores_ks -profile:v 3 " + ("" if png else "-c:a pcm_s16le ") + "out.mov")[j]
    return dict(command=f"-y {source} {dest}")


def matrix():
    result = {}
    for group, sources in SOURCES.items():
        grid = []
        for i, (name, ext, base) in enumerate(sources):
            cells = []
            for j, dest in enumerate(OUTPUTS[group]):
                if j < len(base) and base[j]:
                    cells.append(dict(case=base[j]))
                    continue
                cell = recipe(group, ext, j)
                if "command" in cell:
                    cell.update(id=f"{group[0]}{i+1}{j+1}", name=f"{name} → {dest}")
                cells.append(cell)
            grid.append(dict(name=name, cells=cells))
        result[group] = dict(outputs=OUTPUTS[group], inputs=grid)
    return result


def jobs():
    return {cell["id"]: cell for table in matrix().values() for source in table["inputs"]
            for cell in source["cells"] if "id" in cell}


def prepare(a, original, root):
    for src in original.iterdir():
        if src.is_file():
            (root / src.name).symlink_to(src)
    for ext, flags in (("mov", "-c copy"), ("mkv", "-c copy"), ("ts", "-c copy"),
                       ("m3u8", "-c copy -f hls -hls_time 2 -hls_playlist_type vod -hls_segment_filename part%d.ts"),
                       ("webm", "-c:v libvpx-vp9 -crf 30 -b:v 0 -c:a libopus -b:a 96k")):
        subprocess.run([a.ffmpeg, "-v", "error", "-nostdin", "-i", "short.mp4", *flags.split(), "short." + ext],
                       cwd=root, timeout=300, check=True)
    a.media = root


def run(a, engine, words, folder, *, prefer=False):
    env = checks.ENV
    if engine == "bb":
        env = dict(env, SMEAR_SAY="1", SMEAR_FFMPEG=a.ffmpeg)
        if prefer:
            env["SMEAR_USE"] = "ours"
    for file in folder.glob("out*"):
        if not file.is_symlink():
            file.unlink()
    binary = a.smear if engine == "bb" else a.ffmpeg
    start = time.perf_counter()
    p = subprocess.run([binary, *words], env=env, cwd=folder, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=300)
    elapsed = round((time.perf_counter()-start) * 1000, 4)
    log = p.stderr.decode(errors="replace")
    if p.returncode:
        raise ValueError(f"{engine} exited {p.returncode} · " + log.strip()[-360:])
    checks.check((folder / words[-1]).stat().st_size > 0, "missing output")
    if engine == "ff":
        return elapsed, None
    if "smear: done by smear:" in log:
        return elapsed, "native"
    if "smear: ffmpeg does it" in log:
        return elapsed, "delegated"
    raise ValueError("unconfirmed execution route")


def check_pair(a, words, outputs):
    case = 60 if words[-1].endswith(".mov") else 6 if "-c" in words and "copy" in words else 0
    metrics = {name: checks.inspect_media(a, case, words, path) for name, path in outputs.items()}
    checks.compare(a, case, metrics["ffmpeg"], metrics["smear"], (outputs["ffmpeg"], outputs["smear"]))
    return metrics


def measure(a, spec, tmp):
    words = shlex.split(spec["command"])
    folders = {k: tmp / k for k in ("ff", "bb")}
    for folder in folders.values():
        folder.mkdir()
        for source in a.media.iterdir():
            if source.name in words or source.name.endswith(".ts") or source.match("img????.png") and "img%04d.png" in words:
                (folder / source.name).symlink_to(source)
    # The untimed installed-policy check doubles as the warm-up. Probe the
    # optional native route separately for handoffs and discard both times.
    _, route = run(a, "bb", words, folders["bb"])
    if route == "delegated":
        _, preferred = run(a, "bb", words, folders["bb"], prefer=True)
        return dict(route=route, optIn=preferred == "native")
    run(a, "ff", words, folders["ff"])
    result = {"bb": [], "ff": [], "issues": [], "route": route}
    for i in range(a.runs):
        for k in (("ff", "bb") if i % 2 == 0 else ("bb", "ff")):
            value, seen = run(a, k, words, folders[k])
            if k == "bb":
                checks.check(seen == route, "route changed during timing")
            result[k].append(value)
    try:
        outputs = {"ffmpeg": folders["ff"] / words[-1], "smear": folders["bb"] / words[-1]}
        result["metrics"] = check_pair(a, words, outputs)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        result["issues"] = [reason(exc)]
    return result


def reason(error):
    return re.sub(r"(?:/Users/|/home/|/tmp/|/var/|/private/|/content/|/dev/shm/)\S+", "[path]", str(error))[-400:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smear", type=checks.executable)
    parser.add_argument("media", type=Path)
    parser.add_argument("report", type=Path)
    ffmpeg_reference.arguments(parser)
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", nargs="+", choices=jobs())
    a = ffmpeg_reference.checked(parser)
    if a.runs <= 0 or a.runs % 2:
        parser.error("choose an even positive run count")
    specs = jobs()
    report = dict(snapshot(a), jobs=specs)
    saved = {}
    if a.report.exists():
        if not a.resume:
            parser.error("use a new file or --resume")
        saved = json.loads(a.report.read_text())
        checks.check(all(saved.get(k) == v for k, v in report.items()), "inputs changed")
    rows = report["rows"] = saved.get("rows", {})
    with tempfile.TemporaryDirectory(dir=a.report.parent) as directory:
        prepare(a, a.media.resolve(), Path(directory).resolve())
        # Do cheap copy, audio and still image cells before the long encodes.
        queue = sorted(a.only or specs, key=lambda k: (k.startswith("V") and k[2] in "4567", k[2], k[1]))
        for key in queue:
            if key in rows and "error" not in rows[key]:
                continue
            print(key, specs[key]["command"], flush=True)
            try:
                with tempfile.TemporaryDirectory(dir=a.report.parent) as tmp:
                    rec = measure(a, specs[key], Path(tmp).resolve())
            except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
                rec = dict(error=reason(exc))
            rows[key] = rec
            print(key, rec.get("route"), rec.get("issues", rec.get("error", "")), flush=True)
            stage = a.report.with_suffix(".pending")
            stage.write_text(json.dumps(report, indent=1, allow_nan=False) + "\n")
            os.replace(stage, a.report)
    return int(any("error" in r or r.get("issues") for r in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
