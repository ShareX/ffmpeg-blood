"""Makes the raw test clips: media.py SOURCES OUT_DIR
SOURCES holds the clips named in FETCH; missing ones are fetched. Nothing of this is kept in the repository.

Sources and terms:
- xiph.org test media, https://media.xiph.org/video/derf/: park_joy, crowd_run, ducks_take_off, old_town_cross, in_to_tree
  (SVT High Definition Multi Format Test Set, Sveriges Television), pedestrian_area, tractor (TU Muenchen), shields, parkrun,
  mobcal (SVT). The page calls them "believed to be freely redistributable".
- Big Buck Bunny, (c) Blender Foundation, www.bigbuckbunny.org, CC BY 3.0
- "screen" is made here with ffmpeg.
"tune" clips were used while the code was written, "check" clips only for the final numbers."""
import os, shlex, subprocess, sys

XIPH = "https://media.xiph.org/video/derf/y4m/"
UHD, HD, HD7, SD = (3840, 2160), (1920, 1080), (1280, 720), (640, 360)
# name: (use, source, format, size, frames wanted)
CLIPS = {
    "park_joy_4k": ("tune", "park_joy_2160p50", "yuv420p", UHD, 96),
    "screen_4k": ("tune", "screen", "yuv420p", UHD, 96),
    "crowd_run_4k": ("check", "crowd_run_2160p50", "yuv420p", UHD, 96),
    "old_town_4k": ("check", "old_town_cross_2160p50", "yuv420p", UHD, 96),
    "bunny_4k": ("check", "bunny", "yuv420p", UHD, 96),
    "park_joy_hd": ("tune", "park_joy_1080p50", "yuv420p", HD, 300),
    "tractor_hd": ("check", "tractor_1080p25", "yuv420p", HD, 300),
    "pedestrian_hd": ("check", "pedestrian_area_1080p25", "yuv420p", HD, 300),
    "ducks_hd": ("check", "ducks_take_off_1080p50", "yuv420p", HD, 300),
    "parkrun_720": ("tune", "720p50_parkrun_ter", "yuv420p", HD7, 400),
    "shields_720": ("check", "720p50_shields_ter", "yuv420p", HD7, 400),
    "mobcal_720": ("check", "720p50_mobcal_ter", "yuv420p", HD7, 400),
    "in_to_tree_720": ("check", "in_to_tree_420_720p50", "yuv420p", HD7, 400),
}
CHECK = {s: [c for c, v in CLIPS.items() if v[3] == s] for s in (UHD, HD, HD7)}
# format, size before, size after, clips
JOBS = [("yuv420p", UHD, HD, CHECK[UHD]), ("yuv420p", HD, HD7, CHECK[HD]), ("yuv420p", HD, SD, CHECK[HD]), ("yuv420p", HD7, HD, CHECK[HD7])]
for fmt in ("yuv422p10le", "rgb24", "gray"):
    JOBS += [(fmt, UHD, HD, ["park_joy_4k", "crowd_run_4k"]), (fmt, HD, HD7, ["park_joy_hd", "tractor_hd"]), (fmt, HD, SD, ["park_joy_hd", "tractor_hd"]), (fmt, HD7, HD, ["parkrun_720", "shields_720"])]


def run(cmd):
    if cmd.startswith("ffmpeg "):
        from commands import ffmpeg_path
        cmd = shlex.quote(ffmpeg_path()) + cmd[len("ffmpeg"):]
    subprocess.run(cmd, shell=True, check=True)


def source(folder, name, size, frames):
    """The clip as ffmpeg input options."""
    p = f"{folder}/{name}.y4m"
    if name == "bunny":
        if not os.path.exists(p):
            run(f"ffmpeg -v error -nostdin -y -ss 200 -i http://distribution.bbb3d.renderfarming.net/video/mp4/bbb_sunflower_2160p_30fps_normal.mp4 -an -frames:v {frames} -pix_fmt yuv420p {p}")
    elif name == "screen":
        if not os.path.exists(p):
            text = f"{folder}/code.txt"
            with open(text, "w") as f:
                f.write("\n".join(f"fn step_{i:02d}(state: u64, input: [u8]) -> u64 {{ state + {i * 37 % 101} }}" for i in range(90)))
            d = "drawtext=font=monospace"
            run(f"""ffmpeg -v error -nostdin -y -f lavfi -i color=0x1e2030:s=3840x2160:r=30 -frames:v {frames} -vf "{d}:textfile={text}:fontsize=36:line_spacing=14:fontcolor=0xd5daf0:x=900:y='140-6*n',drawbox=x=0:y=0:w=760:h=ih:color=0x282c40:t=fill,drawbox=x=0:y=0:w=iw:h=96:color=0x3a5fcd:t=fill,drawbox=x=2100:y=700:w=1300:h=760:color=0xf5f5f5:t=fill,{d}:text='Save changes?':fontsize=64:fontcolor=0x222222:x=2200:y=900" -pix_fmt yuv420p {p}""")
    elif not os.path.exists(p):
        n = size[0] * size[1] * 3 // 2 + 6
        first = subprocess.run(f"curl -sSfL -r 0-200 {XIPH}{name}.y4m | head -1", shell=True, stdout=subprocess.PIPE, check=True).stdout
        with open(p + ".part", "wb") as f:
            f.write(first)
        k = 48 if size == UHD else 100
        run(f"curl -sSfL -r {len(first) + 100 * n}-{len(first) + (100 + k) * n - 1} {XIPH}{name}.y4m >> {p}.part && mv {p}.part {p}")
    return p


def make(src, out, clip, fmt, frames=None):
    """The clip as raw frames in `fmt`; short sources are repeated until there are enough frames."""
    _, name, _, size, count = CLIPS[clip]
    path = f"{out}/{clip}.{fmt}"
    if not os.path.exists(path):
        # 10 bit: the lower bits are noise, so that they are not all 0.
        change = {"yuv422p10le": "-vf zscale=dither=random,format=yuv422p10le", "yuv420p": ""}.get(fmt, f"-pix_fmt {fmt}")
        run(f"ffmpeg -v error -nostdin -y -stream_loop -1 -i {source(src, name, size, count)} -frames:v {frames or count} {change} -f rawvideo {path}.part && mv {path}.part {path}")
    return path


if __name__ == "__main__":
    src, out = sys.argv[1:3]
    os.makedirs(src, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    for c, v in CLIPS.items():
        source(src, v[1], v[3], v[4])
        print(c, flush=True)
    for fmt, a, b, clips in JOBS:
        for c in clips:
            make(src, out, c, fmt, 3)
