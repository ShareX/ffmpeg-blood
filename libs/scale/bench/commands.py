"""The commands that are compared, and how one run is timed. Input and output are in memory (/dev/shm)."""
import os, resource, shutil, subprocess, sys, threading, time
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "dropin" / "tools"))
from ffmpeg_reference import VERSION, pair
sys.path.pop(0)

SHM = "/dev/shm/bbscale"


@lru_cache(maxsize=1)
def ffmpeg_path():
    return pair()[0]


def vf(kind, fmt, b, name):
    s = f"{b[0]}:{b[1]}"
    keys_scale, keys_z = (":param0=0:param1=0.5", ":param_a=0:param_b=0.5") if name == "bicubic" else ("", "")
    down = 128 if fmt.startswith("yuv420") else 0
    places = f":in_h_chr_pos=0:in_v_chr_pos={down}:out_h_chr_pos=0:out_v_chr_pos={down}" if fmt.startswith("yuv") else ""
    more = "+accurate_rnd" + ("+full_chroma_inp+full_chroma_int" if fmt == "rgb24" else "")
    if kind == "zscale":
        return f"zscale={s}:filter={name}{':cin=left:c=left' if fmt.startswith('yuv') else ''}{keys_z}"
    return f"scale={s}:flags={name}{more if kind == 'scale' else ''}{places}{keys_scale}"


def ffmpeg(kind, threads, parts, fmt, a, b, name, src, frames, y4m=False, apart=False):
    """A list of commands that run at the same time. With several parts each makes some of the frames. They write to the right
    places of one file through standard output, which `once` opens for them, or with `apart` to files of their own, which
    is less than what was asked for. kind: scale (accurate), quick (scale without accurate_rnd) or zscale."""
    from exact import frame_bytes
    r = []
    for i in range(parts):
        first, end = frames * i // parts, frames * (i + 1) // parts
        c = [ffmpeg_path(), "-v", "error", "-nostdin", "-y", "-filter_threads", str(threads)]
        if y4m:
            c += ["-i", src + ".y4m"]
        else:
            c += ["-f", "rawvideo", "-pix_fmt", fmt, "-s", f"{a[0]}x{a[1]}"]
            c += ["-skip_initial_bytes", str(first * frame_bytes(fmt, *a))] if first else []
            c += ["-i", src]
        c += ["-frames:v", str(end - first)] if parts > 1 else []
        c += ["-vf", vf(kind, fmt, b, name), "-pix_fmt", fmt, "-f", "yuv4mpegpipe" if y4m else "rawvideo"]
        c += [f"{SHM}/out{i}"] if parts == 1 or apart else [f"pipe:1@{first * frame_bytes(fmt, *b)}"]
        r.append(c)
    return r


def bbscale(tool, threads, fmt, a, b, name, src, y4m=False):
    size = ["--size", f"{b[0]}x{b[1]}", "--filter", name, "--threads", str(threads)]
    if y4m:
        return [[tool] + size + ["--chroma", "left", src + ".y4m", "-o", SHM + "/out0"]]
    return [[tool, "--in-size", f"{a[0]}x{a[1]}", "--format", fmt] + size + [src, "-o", SHM + "/out0"]]


def one_core(cmds):
    return [["taskset", "-c", "1"] + c for c in cmds]


def once(cmds, want=None):
    """Seconds, processor seconds and the highest memory of one process in MB. The old output is removed first."""
    for f in os.listdir(SHM):
        if f.startswith("out"):
            os.remove(f"{SHM}/{f}")
    peak = [0] * len(cmds)
    a = resource.getrusage(resource.RUSAGE_CHILDREN)
    t = time.perf_counter()
    ps = []
    for c in cmds:
        out, at = None, c[-1].split("@")
        if at[0] == "pipe:1":
            out = os.open(SHM + "/out0", os.O_WRONLY | os.O_CREAT, 0o644)
            os.lseek(out, int(at[1]), os.SEEK_SET)
            c = c[:-1] + ["pipe:1"]
        ps.append(subprocess.Popen(c, stdout=out, stderr=subprocess.PIPE))
        if out:
            os.close(out)
    cpu = 0
    for i, p in enumerate(ps):
        _, status, use = os.wait4(p.pid, 0)
        p.returncode = os.waitstatus_to_exitcode(status)
        peak[i] = use.ru_maxrss
        cpu += use.ru_utime + use.ru_stime
    t = time.perf_counter() - t
    for p in ps:
        if p.returncode:
            raise SystemExit(f"failed: {cmds}\n{p.stderr.read().decode()}")
        p.stderr.close()
    size = sum(os.path.getsize(f"{SHM}/{f}") for f in os.listdir(SHM) if f.startswith("out"))
    if want and size != want:
        raise SystemExit(f"{size} bytes instead of {want}: {cmds}")
    return t, cpu, sum(peak) / 1024


def middle(x):
    x = sorted(x)
    return (x[(len(x) - 1) // 2] + x[len(x) // 2]) / 2


def bring(path):
    """Copies a clip to memory, in place of all others, and drops it from the file cache, which would otherwise have to be
    cleared page by page while the output is written."""
    os.makedirs(SHM, exist_ok=True)
    to = f"{SHM}/{os.path.basename(path)}"
    if not os.path.exists(to):
        for f in os.listdir(SHM):
            os.remove(f"{SHM}/{f}")
        shutil.copyfile(path, to)
    fd = os.open(path, os.O_RDONLY)
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    os.close(fd)
    return to
