"""Compare bare -i with FFmpeg and smear-probe. Run input_report.py SMEAR."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

smear = Path(sys.argv[1]).resolve()
clean = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
# Match file and stream indexes, optional track IDs and language, then codec.
stream = re.compile(rb"^  Stream #0:(\d+)(?:\[0x[0-9a-f]+\])?(?:\([a-z]{3}\))?: "
                    rb"(Audio|Video|Subtitle|Data): ([a-z0-9_]+)", re.M)


def run(*cmd, env=clean, status=0):
    p = subprocess.run(cmd, env=env, cwd=root, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30)
    assert p.returncode == status, (cmd, p.returncode, p.stderr[-600:])
    return p


def make(*args):
    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=r=48000:d=1", *args)


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    probe = root / "smear-probe"
    probe.symlink_to(smear)
    alone = dict(clean, PATH=str(root), SMEAR_SAY="1")
    make("-c:a", "libopus", "voice.opus")
    make("-c:a", "libopus", "-ac", "2", "talk space.webm")
    make("-c:a", "aac", "song.m4a")
    run("ffmpeg", "-v", "error", "-i", "song.m4a", "-map", "0:a", "-map", "0:a", "-c", "copy", "duo.m4a")
    for ext, encoder, audio in [("webm", "libvpx-vp9", "libopus"), ("mp4", "libx264", "aac")]:
        make("-f", "lavfi", "-i", "testsrc2=s=160x96:r=10:d=1", "-map", "1:v",
             "-map", "0:a", "-map", "0:a", "-c:v", encoder, "-c:a", audio, f"multi.{ext}")

    inputs = ["voice.opus", "talk space.webm", "song.m4a", "duo.m4a", "multi.mp4", "multi.webm"]
    encoders = run("ffmpeg", "-v", "error", "-encoders").stdout
    if b"libsvtav1" in encoders or b"libaom-av1" in encoders:
        encoder = (["libaom-av1", "-cpu-used", "8", "-threads", "2"] if b"libaom-av1" in encoders
                   else ["libsvtav1", "-preset", "12", "-svtav1-params", "lp=2"])
        make("-f", "lavfi", "-i", "testsrc2=s=160x96:r=10:d=1", "-c:v", *encoder,
             "-c:a", "libopus", "av1.webm")
        inputs.append("av1.webm")
    for name in inputs:
        path = "file:" + name
        ref = run("ffmpeg", "-hide_banner", "-i", path, status=1).stderr
        expected = stream.findall(ref)
        count = 3 if name.startswith("multi") else 2 if name in ("av1.webm", "duo.m4a") else 1
        assert len(expected) == count, ref
        report = run(smear, "-hide_banner", "-i", path, env=dict(clean, SMEAR_USE="ours"), status=1)
        assert not report.stdout and report.stderr.startswith(b"Input #0, "), report
        assert stream.findall(report.stderr) == expected, report
        assert b"from '" + path.encode() + b"':" in report.stderr
        assert report.stderr.endswith(b"At least one output file must be specified\n")
        query = run(probe, "-v", "error", "-show_streams", path, env=alone)
        assert b"done by smear" in query.stderr, query
        assert re.findall(rb"^codec_name=(.*)$", query.stdout, re.M) == [x[2] for x in expected]
        for arg in (name, path):
            p = run(smear, "-i", arg, env=alone, status=1)
            assert not p.stdout and b"done by smear" in p.stderr, p.stderr
            assert p.stderr.startswith(b"ffmpeg version") and stream.findall(p.stderr) == expected
            if name == "talk space.webm":
                assert b"Stream #0:0: Audio: opus, 48000 Hz, stereo" in p.stderr
        print(name, [x[2].decode() for x in expected])

    if os.name == "posix":
        (root / "broken.webm").write_bytes(b"not a recording")
        fallback = dict(clean, SMEAR_FFMPEG="/bin/echo")
        for args in (["-i", "file:broken.webm"], ["-i", "missing"], ["-i", "pipe:0"],
                     ["-hide_banner", "-i", "https://example.invalid/audio"],
                     ["-i", "voice.opus", "-i", "song.m4a"]):
            p = run(smear, *args, env=fallback)
            assert p.stdout == (" ".join(args) + "\n").encode() and not p.stderr, p
        p = run(smear, "-i", "file:voice.opus", env=dict(fallback, SMEAR_USE="ffmpeg"))
        assert p.stdout == b"-i file:voice.opus\n" and not p.stderr

print("Input reports passed")
