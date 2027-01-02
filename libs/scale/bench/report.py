"""The tables of docs/scale.md from the raw results: report.py RESULTS_DIR
An ffmpeg command counts as "of the same quality" for a case if its PSNR in quality.json is at most 0.1 dB below that of
bbscale. Ratios are medians of ten runs divided by each other."""
import collections, json, sys
from commands import VERSION, middle

D = sys.argv[1]


def read(name):
    with open(D + "/" + name + ".json") as f:
        data = json.load(f)
    if any(row.get("ffmpeg_version") != VERSION for row in data):
        sys.exit(f"Expected {name} results for FFmpeg {VERSION}")
    return data


quality = read("quality")
Q = {(r["format"], r["clip"], tuple(r["b"]), r["filter"]): r["results"] for r in quality}
USE = {r["clip"]: r["use"] for r in quality}
cases = collections.defaultdict(dict)
for r in read("speed"):
    cases[(r["table"], r["format"], r["clip"], tuple(r["a"]), tuple(r["b"]), r["filter"])][r["command"]] = r
KIND = {"zscale": "zscale", "scale": "scale accurate"}


def t(r):
    return middle(r["seconds"])


def span(r):
    return f"{t(r) * 1000:.0f} ({min(r['seconds']) * 1000:.0f} to {max(r['seconds']) * 1000:.0f})"


def med(x):
    return f"{middle(x):.2f}" if x else "-"


def summary(values):
    if not values:
        return "no matches"
    return f"median {med(values)}, {min(values):.2f} to {max(values):.2f}"


rows = []
for (table, fmt, clip, a, b, name), c in cases.items():
    q = Q.get((fmt, clip, b, name))
    if q is None:
        sys.exit(f"Missing quality measurement for {fmt} {clip} {b} {name}")
    us = c["bbscale"]
    others = {k: r for k, r in c.items() if k != "bbscale" and "apart" not in k}
    same = {k: r for k, r in others.items() if q[KIND[k.split()[1]]]["psnr"] >= q["bbscale"]["psnr"] - 0.1}
    usual = c.get(f"{VERSION} zscale threads 4 parts 1")
    best = min(others, key=lambda k: t(others[k]))
    fair = min(same, key=lambda k: t(same[k])) if same else None
    rows.append(dict(table=table, format=fmt, clip=clip, job=f"{a[1]}p to {b[1]}p", filter=name, us=us, best=best, fair=fair, any=t(others[best]) / t(us), same=t(same[fair]) / t(us) if fair else None, usual=t(usual) / t(us) if usual else None, apart=min([t(r) for k, r in c.items() if "apart" in k], default=0) / t(us), c=c))

for table in ("four", "one", "pipe"):
    print(f"\n## {table}\n")
    sel = [r for r in rows if r["table"] == table and r["format"] == "yuv420p"]
    print("| Job | Clips | Filter | bbscale, ms per frame | Same quality | Any quality |" + (f" Parts in separate files | Single command of {VERSION} |" if table == "four" else ""))
    print("|---" * (8 if table == "four" else 6) + "|")
    for job in ("2160p to 1080p", "1080p to 720p", "1080p to 360p", "720p to 1080p"):
        for name in ("bilinear", "bicubic", "lanczos"):
            s = [r for r in sel if r["job"] == job and r["filter"] == name]
            if s:
                print(f"| {job} | {len(s)} | {name} | {middle([t(r['us']) / r['us']['frames'] for r in s]) * 1000:.2f} | {med([r['same'] for r in s if r['same']])} | {med([r['any'] for r in s])} |" + (f" {med([r['apart'] for r in s])} | {med([r['usual'] for r in s])} |" if table == "four" else ""))
    for what, pick in (("all", lambda r: True), ("tune", lambda r: USE[r["clip"]] == "tune"), ("check", lambda r: USE[r["clip"]] == "check"), ("lanczos", lambda r: r["filter"] == "lanczos")):
        s = [r for r in sel if pick(r)]
        if not s:
            continue
        x = [r["same"] for r in s if r["same"]]
        y = [r["any"] for r in s]
        count = "1 case" if len(s) == 1 else f"{len(s)} cases"
        print(f"\n{what} · {count} · same quality ({summary(x)}) · any quality ({summary(y)})"
              + (f" · separate files {med([r['apart'] for r in s])} · single command of {VERSION} {med([r['usual'] for r in s])}"
                 if table == "four" else ""))

print("\n## other formats\n\n| Format | Filter | Same quality | Any quality |\n|---|---|---|---|")
for r in rows:
    if r["format"] != "yuv420p":
        print(f"| {r['format']} | {r['filter']} | {med([r['same']]) if r['same'] else '-'} | {r['any']:.2f} |")

print("\n## every case, four processors: ms for all frames, median (range); processor seconds\n")
print("| Clip | Job | Filter | bbscale | cpu | fastest of the same quality | ms | cpu | times | fastest of any | times |\n" + "|---" * 11 + "|")
for r in rows:
    if r["table"] == "four" and r["format"] == "yuv420p":
        if not r["fair"]:
            u = r["us"]
            print(f"| {r['clip']} | {r['job']} | {r['filter']} | {span(u)} | {middle(u['cpu']):.2f} | none | | | | {r['best']} | {r['any']:.2f} |")
            continue
        u, f = r["us"], r["c"][r["fair"]]
        print(f"| {r['clip']} | {r['job']} | {r['filter']} | {span(u)} | {middle(u['cpu']):.2f} | {r['fair']} | {span(f)} | {middle(f['cpu']):.2f} | {r['same']:.2f} | {r['best']} | {r['any']:.2f} |")
