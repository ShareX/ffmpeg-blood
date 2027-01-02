#!/usr/bin/env python3
"""Check display clocks and planar samples. Run indexed.py PAIRS with FFmpeg and libx265."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def check(pairs):
    def ff(*args):
        return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args], timeout=60)

    def run(path, which, workers, indices, error=False):
        result = subprocess.run([pairs, path, which, str(workers), *map(str, indices)],
                                env={"PATH": "/nonexistent"}, capture_output=True, timeout=30)
        if error:
            assert result.returncode == 1 and not result.stdout and result.stderr, result.args
            return
        assert result.returncode == 0, (result.args, result.stderr[-500:])
        rows = [tuple(map(int, line.split(b","))) for line in result.stderr.splitlines()]
        return rows, result.stdout

    def reference(path):
        fields = "stream=index,time_base:frame=stream_index,pts,pict_type"
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v",
                          "-show_frames", "-show_entries", fields, "-of", "json", path], timeout=30))
        out = {}
        for stream in info["streams"]:
            k = stream["index"]
            frames = [f for f in info["frames"] if f["stream_index"] == k]
            assert any(f["pict_type"] == "B" for f in frames)
            num, scale = map(int, stream["time_base"].split("/"))
            raw = ff("-i", path, "-map", f"0:{k}", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
            n = 192 * 128 * 3 // 2
            assert num == 1 and len(raw) == n * len(frames)
            out[k] = [((k, i, f["pts"], scale), raw[n * i:n * (i + 1)]) for i, f in enumerate(frames)]
        assert list(out) == [0, 2] and out[0][0][1] != out[2][0][1]
        return out

    video = "testsrc2=size=192x128:rate=24:duration=3"
    ff("-f", "lavfi", "-i", video, "-f", "lavfi", "-i", "sine=duration=3",
       "-f", "lavfi", "-i", video + ",hflip,negate", "-map", "0:v", "-map", "1:a", "-map", "2:v",
       "-c:a", "aac", "-c:v", "libx265", "-tag:v", "hvc1", "-video_track_timescale", "24000",
       "-x265-params", "log-level=error:pools=2:bframes=4:b-adapt=0:keyint=24:scenecut=0:open-gop=1", "a.mp4")
    for name, second in (("both.mov", "0:v:1"), ("late.mov", "1:v:1")):
        ff("-itsoffset", "0.5", "-i", "a.mp4", "-i", "a.mp4",
           "-map", "0:v:0", "-map", "1:a", "-map", second, "-c", "copy", name)
    sparse = [0, 1, 21, 22, 23, 24, 25, 48, 68, 71]
    for path in ("a.mp4", "both.mov"):
        ref = reference(path)
        assert len(ref[0]) == len(ref[2]) == 72
        assert (ref[0][0][0][2] > 0) == (path == "both.mov")
        for which, workers, selected in (("pair", 3, []), ("pair", 1, sparse), ("pair", 3, [68, 71]), ("1", 2, [23])):
            tracks = [0, 2] if which == "pair" else [2]
            want = [ref[k][i] for i in selected or range(72) for k in tracks]
            clocks, raw = run(path, which, workers, selected)
            assert clocks == [c for c, _ in want], (path, which, clocks[:4])
            assert raw == b"".join(data for _, data in want), (path, which, selected)

    data = Path("a.mp4").read_bytes()
    Path("short.mp4").write_bytes(data[:len(data) // 2])
    for indices in ([72], [2, 2], [2, 1]):
        run("a.mp4", "pair", 3, indices, error=True)
    run("a.mp4", "2", 1, [0], error=True)
    run("short.mp4", "pair", 1, [0], error=True)
    run("late.mov", "pair", 3, [0], error=True)
    print("HEVC display indices, timestamps, pairs and errors passed")


if __name__ == "__main__":
    tool = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        check(tool)
