#!/usr/bin/env python3
"""Select the test reference. Only an explicit build may download anything."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# Update these together, by hand, after checking the upstream release signature.
# https://ffmpeg.org/download.html#verify
VERSION = "9.1"
SHA256 = "1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433"
TOOLS = ("ffmpeg", "ffprobe")
SOURCE = f"https://ffmpeg.org/releases/ffmpeg-{VERSION}.tar.xz"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent if HERE.parts[-2:] == ("dropin", "tools") else HERE
PREFIX = ROOT / "build" / f"ffmpeg-{VERSION}"
BUILD = "python3 dropin/tools/ffmpeg_reference.py build"


def default(tool):
    local = PREFIX / "bin" / tool
    return os.environ.get(tool.upper()) or (str(local) if local.exists() else tool)


def verify(tool, candidate):
    path = shutil.which(candidate)
    if not path:
        raise ValueError(f"missing {candidate}. Run {BUILD}")
    path = os.path.abspath(path)
    try:
        banner = subprocess.check_output([path, "-version"], text=True, timeout=10,
                                         stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"cannot check {path} ({exc})") from exc
    first = banner.partition("\n")[0]
    if first.split()[:3] != [tool, "version", VERSION]:
        raise ValueError(f"expected {tool} {VERSION}, got {first[:120]!r} at {path}. Run {BUILD}")
    return path


def pair(ffmpeg=None, ffprobe=None):
    """Validate both tools before creating fixtures, timing or resuming a run."""
    try:
        return verify("ffmpeg", ffmpeg or default("ffmpeg")), verify("ffprobe", ffprobe or default("ffprobe"))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def arguments(parser):
    for tool in TOOLS:
        parser.add_argument("--" + tool, default=default(tool))


def checked(parser):
    args = parser.parse_args()
    args.ffmpeg, args.ffprobe = pair(args.ffmpeg, args.ffprobe)
    return args


def check_source(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"unexpected SHA-256 for {SOURCE}")


def build(jobs):
    PREFIX.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PREFIX.parent) as tmp:
        archive = Path(tmp) / "source.tar.xz"
        subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https", "-o", archive, SOURCE], check=True)
        check_source(archive)
        subprocess.run(["tar", "-xf", archive, "-C", tmp], check=True)
        src = Path(tmp) / f"ffmpeg-{VERSION}"
        flags = """--disable-doc --disable-ffplay --disable-shared --enable-static --enable-gpl
                   --enable-version3 --enable-libx264 --enable-libx265 --enable-libfreetype
                   --enable-libharfbuzz --enable-libfribidi --enable-libfontconfig --enable-libass
                   --enable-libopus --enable-libmp3lame --enable-libwebp --enable-libvpx
                   --disable-autodetect --enable-zlib --disable-debug""".split()
        if sys.platform == "darwin" and shutil.which("brew"):
            brew = subprocess.check_output(["brew", "--prefix"], text=True).strip()
            flags.extend([f"--extra-cflags=-I{brew}/include", f"--extra-ldflags=-L{brew}/lib"])
        subprocess.run(["./configure", f"--prefix={PREFIX}", *flags], cwd=src, check=True)
        subprocess.run(["make", f"-j{jobs}", *TOOLS], cwd=src, check=True)
        for tool in TOOLS:
            verify(tool, str(src / tool))
        dest = PREFIX / "bin"
        dest.mkdir(parents=True, exist_ok=True)
        for tool in TOOLS:
            os.replace(src / tool, dest / tool)
        print(dest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest="mode", required=True)
    modes.add_parser("build", help="build the pinned release locally").add_argument(
        "-j", type=int, default=min(8, os.cpu_count() or 1))
    modes.add_parser("check", help="print the validated paths and version")
    modes.add_parser("run", help="run a test or benchmark with these tools on PATH").add_argument(
        "command", nargs=argparse.REMAINDER)
    args = p.parse_args()
    if args.mode == "build":
        if args.j < 1:
            p.error("use a positive job count")
        build(args.j)
        return
    ff, probe = pair()
    if args.mode == "check":
        print(f"FFmpeg {VERSION}\n{ff}\n{probe}")
        return
    if not args.command:
        p.error("supply a command to run")
    path = os.pathsep.join((os.path.dirname(ff), os.path.dirname(probe), os.environ.get("PATH", "")))
    for name, binary in zip(TOOLS, (ff, probe)):
        found = shutil.which(name, path=path)
        if not found or not os.path.samefile(found, binary):
            p.error(f"cannot put {binary} on PATH as {name}")
    env = dict(os.environ, FFMPEG=ff, FFPROBE=probe, PATH=path)
    os.execvpe(args.command[0], args.command, env)


if __name__ == "__main__":
    main()
