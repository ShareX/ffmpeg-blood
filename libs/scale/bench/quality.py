"""PSNR and SSIM of bbscale and ffmpeg against the exact filter in exact.py: quality.py BBSCALE MEDIA OUT.json [WORDS]
MEDIA holds the raw clips that media.py makes. WORDS leaves out rows whose label does not have them all.
Three frames per clip (first, middle, last). Every number is the PSNR over all planes, per plane, and the mean SSIM of
the first plane."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from commands import VERSION, ffmpeg_path
from exact import *
from media import CLIPS, JOBS

BB, M, OUT = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]


def ffmpeg(fmt, a, b, vf, src):
    cmd = [ffmpeg_path(), "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", fmt, "-s",
           f"{a[0]}x{a[1]}", "-i", src, "-vf", vf, "-f", "rawvideo", "-pix_fmt", fmt, "-"]
    return subprocess.run(cmd, stdout=subprocess.PIPE, check=True).stdout


def filters(fmt, b, name):
    """The commands of ffmpeg that make the same filter, by name."""
    s = f"{b[0]}:{b[1]}"
    keys_scale, keys_z = (":param0=0:param1=0.5", ":param_a=0:param_b=0.5") if name == "bicubic" else ("", "")
    down = 128 if fmt.startswith("yuv420") else 0
    # For full chroma or none there is nothing to say about places.
    places = f":in_h_chr_pos=0:in_v_chr_pos={down}:out_h_chr_pos=0:out_v_chr_pos={down}" if fmt.startswith("yuv") else ""
    z = ":cin=left:c=left" if fmt.startswith("yuv") else ""
    r = {"scale": f"scale={s}:flags={name}{places}{keys_scale}", "scale accurate": f"scale={s}:flags={name}+accurate_rnd{places}{keys_scale}", "zscale": f"zscale={s}:filter={name}{z}{keys_z}"}
    if fmt == "rgb24":
        # Without these flags scale leaves out every other chroma sample of RGB.
        r["scale accurate"] = f"scale={s}:flags={name}+accurate_rnd+full_chroma_inp+full_chroma_int{keys_scale}"
    return r


def job(x):
    fmt, clip, a, b, name = x
    n, top = frame_bytes(fmt, *a), FORMATS[fmt][4]
    path = f"{M}/{clip}.{fmt}"
    total = os.path.getsize(path) // n
    raw = b""
    with open(path, "rb") as f:
        for i in (0, total // 2, total - 1):
            f.seek(i * n)
            raw += f.read(n)
    e = Exact(fmt, a, b, name)
    refs = [e.scale(raw[i * n:i * n + n]) for i in range(3)]
    with tempfile.NamedTemporaryFile(dir="/dev/shm") as t:
        t.write(raw)
        t.flush()
        made = {k: ffmpeg(fmt, a, b, v, t.name) for k, v in filters(fmt, b, name).items()}
        made["bbscale"] = subprocess.run([BB, "--in-size", f"{a[0]}x{a[1]}", "--size", f"{b[0]}x{b[1]}", "--format", fmt, "--filter", name, t.name, "-o", "-"], stdout=subprocess.PIPE, check=True).stdout
    row = dict(ffmpeg_version=VERSION, format=fmt, clip=clip, a=a, b=b, filter=name, use=CLIPS[clip][0], results={})
    m = frame_bytes(fmt, *b)
    for k, v in list(made.items()) + [("rounded", None)]:
        se, count, ss = np.zeros(3), np.zeros(3), []
        for i in range(3):
            got = [np.rint(p) for p in refs[i]] if v is None else e.read(v[i * m:i * m + m], b)
            for j, (p, q) in enumerate(zip(refs[i], got)):
                se[j] += ((p - q) ** 2).sum()
                count[j] += p.size
            ss.append(ssim(refs[i][0], got[0], top))
        row["results"][k] = dict(psnr=round(psnr(se.sum(), count.sum(), top), 3), planes=[round(psnr(s, c, top), 3) for s, c in zip(se, count) if c], ssim=round(sum(ss) / 3, 7))
    return row


def label(x):
    return f"{x[0]} {x[1]} {x[2][0]}x{x[2][1]} {x[3][0]}x{x[3][1]} {x[4]}"


if __name__ == "__main__":
    ffmpeg_path()
    todo = [(fmt, c, a, b, f) for fmt, a, b, names in JOBS for c in names for f in FILTERS]
    todo = [x for x in todo if all(w in label(x).split() for w in sys.argv[4:])]
    with ProcessPoolExecutor(4) as pool:
        rows = []
        for x, r in zip(todo, pool.map(job, todo)):
            rows.append(r)
            q = r["results"]
            print(f"{label(x):58s}" + "  ".join(f"{k} {q[k]['psnr']:.2f}" for k in q) + f"  | bbscale - zscale {q['bbscale']['psnr'] - q['zscale']['psnr']:+.3f} dB, SSIM {q['bbscale']['ssim'] - q['zscale']['ssim']:+.6f}", flush=True)
    json.dump(rows, open(OUT, "w"), indent=0)
    worst = min(rows, key=lambda r: r["results"]["bbscale"]["psnr"] - r["results"]["zscale"]["psnr"])
    print("worst against zscale:", label((worst["format"], worst["clip"], worst["a"], worst["b"], worst["filter"])), worst["results"]["bbscale"]["psnr"] - worst["results"]["zscale"]["psnr"])
