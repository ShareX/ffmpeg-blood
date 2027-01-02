#!/usr/bin/env python3
"""Bundle a Linux build locally, or run the uploaded bundle on a Colab CPU VM.

Use --pack LINUX_SMEAR OUTPUT.zip to build a bundle. No credentials, repository,
personal media or Drive mount are needed by the VM.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import zipfile

FILES = ("smear", "everyday.txt", "named.txt", "everyday.py", "compare.py",
         "compat_check.py", "media.py", "format_matrix.py", "everyday_report.py", "ffmpeg_reference.py")
RESULTS = ("run", "installed", "standalone", "preferred", "checked", "timing", "compare", "matrix")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack(binary, output):
    from everyday_report import TOOLS

    if set(TOOLS) != set(FILES[1:]):
        raise ValueError("update the benchmark files in colab_cpu.py")
    with binary.open("rb") as stream:
        header = stream.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
        raise ValueError("use a Linux x86-64 smear executable")
    # Reproducible Linux archives use mtime 0. ZIP starts in 1980.
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, strict_timestamps=False) as bundle:
        bundle.write(binary, "smear")
        for name in FILES[1:]:
            bundle.write(Path(__file__).with_name(name), name)
    print("Binary SHA-256", digest(binary))
    print("Bundle SHA-256", digest(output))


def machine():
    def field(file, key):
        for line in Path(file).read_text().splitlines():
            name, _, value = line.partition(":")
            if name.strip() == key:
                return value.strip()
        return "unknown"

    return {"os": platform.freedesktop_os_release().get("PRETTY_NAME", "Linux"),
            "cpu": field("/proc/cpuinfo", "model name"), "vcpus": len(os.sched_getaffinity(0)),
            "memory": field("/proc/meminfo", "MemTotal")}


def run(root):
    bundle = root / "smear-input.zip"
    key = digest(bundle)
    print("Bundle SHA-256", key, flush=True)
    work = root / ("smear-" + key[:16])
    work.mkdir(exist_ok=True)
    with zipfile.ZipFile(bundle) as archive:
        if sorted(archive.namelist()) != sorted(FILES):
            raise ValueError("unexpected files in benchmark bundle")
        for name in FILES:
            (work / name).write_bytes(archive.read(name))
    binary = work / "smear"
    binary.chmod(0o700)
    print("Binary SHA-256", digest(binary), flush=True)
    out = work / "results"
    out.mkdir(exist_ok=True)

    with (work / "benchmark.log").open("a") as log:
        header = datetime.now(timezone.utc).isoformat() + " " + json.dumps(machine())
        print(header, file=log)
        print(header, flush=True)

    def execute(*args):
        with (work / "benchmark.log").open("a") as log:
            with subprocess.Popen([sys.executable, "-u", *args], cwd=work, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
                for line in process.stdout:
                    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
                    print(stamp, line.rstrip(), file=log, flush=True)
                    print(stamp, line.rstrip()[:200], flush=True)
        return process.returncode

    if not (work / "media").exists():
        with tempfile.TemporaryDirectory(dir=work) as directory:
            media = Path(directory) / "media"
            if execute("media.py", "synthetic", media):
                raise RuntimeError("could not generate benchmark inputs")
            media.rename(work / "media")
    status = execute("everyday_report.py", binary, "media", out, "--runs", "6", "--resume")
    matrix = execute("format_matrix.py", binary, "media", out / "matrix.json", "--runs", "6", "--resume")
    # Output differences can cause a nonzero status. Keep the checks for inspection.
    target = root / "smear-results.zip"
    with zipfile.ZipFile(work / "partial.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in RESULTS:
            path = out / (name + ".json")
            data = json.loads(path.read_text())
            if name == "matrix" and set(data["rows"]) != set(data["jobs"]):
                raise ValueError("incomplete matrix")
            archive.write(path, path.name)
        archive.write(work / "benchmark.log", "benchmark.log")
    (work / "partial.zip").replace(target)
    print("Suite and matrix exit codes", status, matrix, flush=True)
    print("Results SHA-256", digest(target), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pack"]:
        if len(sys.argv) != 4:
            raise SystemExit("usage: colab_cpu.py --pack LINUX_SMEAR OUTPUT.zip")
        pack(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        run(Path("/content"))
