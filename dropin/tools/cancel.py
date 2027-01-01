#!/usr/bin/env python3
"""Run cancel.py SMEAR on macOS or Linux. Only processes started here receive signals."""
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import wave


def until(check, message):
    deadline = time.monotonic() + 5
    while not check():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(.01)


def check(binary, root, action):
    # A pipe blocks the worker until we close it. No timing guess about an
    # encode, and no race with opening the source before the worker exists.
    dst = root / "out.wav"
    dst.write_bytes(b"old")
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", ""))
        f.writeframes(bytes(9600))
    env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}
    env.update(PATH="", TMPDIR=str(root), SMEAR_SAY="1", SMEAR_USE="ours")
    p = subprocess.Popen([binary, "-v", "error", "-y", "-i", "-", "out.wav"],
                         cwd=root, env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write(data.getvalue())
        p.stdin.flush()
        until(lambda: any(root.glob("smear-in-*/in")), "worker never opened stdin")
        if action == "reading":
            p.kill()
            assert p.wait(timeout=5) == -signal.SIGKILL
            dst.write_bytes(b"newer")
            # Keep stdin open. The orphan must exit and release its files.
        else:
            p.send_signal(signal.SIGSTOP)
            _, status = os.waitpid(p.pid, os.WUNTRACED)
            assert os.WIFSTOPPED(status)
            p.stdin.close()
            # With the parent paused the complete result stays private.
            until(lambda: any(f.stat().st_size >= 9600 for f in root.glob(".out.wav.smear-*/out")),
                  "no staged WAV")
            assert dst.read_bytes() == b"old"
            if action == "staged":
                p.kill()
                assert p.wait(timeout=5) == -signal.SIGKILL
                dst.write_bytes(b"newer")
            else:
                p.send_signal(signal.SIGCONT)
                assert p.wait(timeout=5) == 0
        until(lambda: set(root.iterdir()) == {dst}, "worker or temporary files left behind")
        log = p.stderr.read()
        if action == "resume":
            assert b"done by smear" in log and dst.read_bytes().startswith(b"RIFF"), log
        else:
            assert b"done by smear" not in log and dst.read_bytes() == b"newer", log
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=5)
        p.stdin.close()
        p.stderr.close()


if __name__ == "__main__":
    if os.name != "posix":
        raise SystemExit("This test requires POSIX signals")
    for action in ("resume", "reading", "staged"):
        with tempfile.TemporaryDirectory() as tmp:
            check(Path(sys.argv[1]).resolve(), Path(tmp), action)
            print(action, "passed")
