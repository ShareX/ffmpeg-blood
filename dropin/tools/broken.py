#!/usr/bin/env python3
"""What happens when the output cannot be written: broken.py SMEAR. Exit status and messages of both programs have to be the same."""
import ffmpeg_reference
import os, re, subprocess, sys, tempfile

tool, FF = os.path.abspath(sys.argv[1]), ffmpeg_reference.pair()[0]
d = tempfile.mkdtemp()
os.chdir(d)
subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=440:d=30:r=48000", "-ac", "2", "s.wav", "-t", "0.1", "tiny.wav", "-t", "20", "s.mp3"], check=True)
HEAD = "| head -c 100 > /dev/null; exit ${PIPESTATUS[0]}"
CASES = [
    ("the reader takes 100 bytes and leaves", "P -i s.wav -f s16le - " + HEAD),
    ("the same from MP3 with another rate", "P -i s.mp3 -ar 16000 -ac 1 -f s16le pipe:1 " + HEAD),
    ("the same in floating point", "P -i s.wav -f f32le - " + HEAD),
    ("the same with SIGPIPE ignored", "trap '' PIPE; P -i s.wav -f s16le - " + HEAD),
    ("the reader never reads", "P -i s.wav -f s16le - | true; exit ${PIPESTATUS[0]}"),
    ("little sound, the reader is gone", "(sleep 0.3; P -i tiny.wav -f s16le -) | true; exit ${PIPESTATUS[0]}"),
    ("no space left", "P -i s.wav -f s16le - > /dev/full"),
    ("no space left for little sound", "P -i tiny.wav -f s16le - > /dev/full"),
    ("standard output is closed", "P -i s.wav -f s16le - >&-"),
    ("standard output can only be read", "P -i s.wav -f s16le - 1< s.wav"),
    ("no space left, the device as a file", "P -y -i s.wav -f s16le /dev/full"),
    ("a limit for the size of files", "ulimit -c 0; ulimit -f 100; P -i s.wav -f s16le - > lim.raw"),
    ("the same with a name", "ulimit -c 0; ulimit -f 100; P -y -i s.wav lim.wav; r=$?; rm -f lim.wav; exit $r"),
    ("all goes well", "P -i s.wav -f s16le - | cat > /dev/null; exit ${PIPESTATUS[0]}"),
]
# The runtime of the program opens /dev/null for a standard output that is closed, so it does not see that; docs/dropin.md names it.
KNOWN = {"standard output is closed"}
bad = 0
for name, line in CASES:
    r = []
    for p in (tool, FF):
        for level in ("error", "quiet"):
            q = subprocess.run(["bash", "-c", line.replace("P ", f"{p} -nostdin -v {level} ")], stdin=subprocess.DEVNULL, capture_output=True)
            r.append((q.returncode, re.sub(r"0x[0-9a-f]+", "0x", q.stderr.decode()).replace(p, "PROGRAM").replace("(core dumped)", "")))
            r[-1] = (r[-1][0], re.sub(r"line 1: +\d+ ", "", r[-1][1]))
    same = r[:2] == r[2:]
    bad += not same and name not in KNOWN
    print("ok  " if same else "known" if name in KNOWN else "BAD ", name, "->", r[0][0], "" if same else f"not {r[2][0]}: {r[0][1]!r} / {r[2][1]!r}")
subprocess.run(["rm", "-r", d])
print(f"{len(CASES)} cases, {bad} not as with ffmpeg")
sys.exit(bad > 0)
