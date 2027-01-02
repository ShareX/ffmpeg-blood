#!/usr/bin/env python3
"""Makes the inputs of the everyday commands and of the checks with ffmpeg.

media.py everyday FILM MUSIC OUT   film.mp4 and the like: 60 s of 1080p out of FILM, sound out of MUSIC
media.py synthetic OUT             the same everyday jobs on a generated 720p pattern and stereo tone
media.py small OUT                 many small, generated files for check.py
media.py films OUT                 small films of every kind that is decoded here, and subtitles

FILM is bbb_sunflower_1080p_30fps_normal.mp4 (Big Buck Bunny, CC BY 3.0, Blender Foundation and Janus Bager Kristensen), or another one for
the second set of numbers. MUSIC is sintel-m+e-st.flac (Sintel, CC BY 3.0, Blender Foundation). Nothing of it is in the repository.
"""
import ffmpeg_reference
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

FF, PROBE = ffmpeg_reference.pair()


def ff(*a):
    subprocess.run([FF, "-v", "error", "-nostdin", "-y", *a], check=True)


def key_after(film, t):
    """The first key picture at or behind a time, so that the film begins with it and hides nothing."""
    r = subprocess.run([PROBE, "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey", "-show_entries", "frame=pts_time", "-read_intervals", f"{t}%+30", "-of", "csv=p=0", film], capture_output=True, text=True, check=True)
    return next(x.strip(",") for x in r.stdout.split() if float(x.strip(",")) >= float(t))


def synthetic(out):
    """Build the everyday inputs without downloading recordings."""
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit("Choose a new or empty input directory")
    with tempfile.TemporaryDirectory() as scratch:
        base = os.path.join(scratch, "base.mp4")
        long = os.path.join(scratch, "long.mp4")
        tone = os.path.join(scratch, "tone.flac")
        ff("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
           "-an", "-c:v", "libx264", "-crf", "22", "-g", "60", "-threads", "4",
           "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", base)
        ff("-stream_loop", "10", "-i", base, "-map", "0:v", "-c", "copy", long)
        ff("-f", "lavfi", "-i", "sine=frequency=731:sample_rate=48000:duration=165",
           "-ac", "2", "-c:a", "flac", tone)
        everyday(long, tone, out, "4", "60", cwebp=shutil.which("cwebp"))


def everyday(film, music, out, start="60", length="60", *, cwebp=None):
    os.makedirs(out, exist_ok=True)
    p = lambda n: os.path.join(out, n)
    ff("-ss", "100", "-t", length, "-i", music, "-ar", "48000", "-c:a", "pcm_s16le", p("song.wav"))
    ff("-ss", key_after(film, start), "-t", length, "-i", film, "-i", p("song.wav"), "-map", "0:v:0", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-map_chapters", "-1", "-shortest", p("film.mp4"))
    jobs = [
        ["-i", p("film.mp4"), "-c", "copy", p("film.mov")],
        ["-i", p("film.mp4"), "-c", "copy", p("film.mkv")],
        ["-i", p("film.mp4"), "-c", "copy", p("film.ts")],
        ["-i", p("film.mp4"), "-c", "copy", "-f", "hls", "-hls_time", "6", "-hls_playlist_type", "vod", p("film.m3u8")],
        ["-ss", "20", "-t", "5", "-i", p("film.mp4"), "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac", "-b:a", "160k", p("short.mp4")],
        ["-i", p("song.wav"), "-b:a", "192k", p("song.mp3")],
        ["-i", p("song.wav"), "-b:a", "160k", p("song.m4a")],
        ["-i", p("song.wav"), "-b:a", "160k", p("sound.m4a")],
        ["-i", p("song.wav"), p("song.flac")],
        ["-i", p("song.wav"), "-ac", "1", "-c:a", "libopus", "-b:a", "48k", p("voice.opus")],
        ["-ss", "30", "-i", p("film.mp4"), "-frames:v", "1", "-pix_fmt", "rgb24", p("photo.png")],
        ["-ss", "30", "-i", p("film.mp4"), "-frames:v", "1", "-q:v", "2", p("photo.jpg")],
        ["-f", "lavfi", "-i", "color=red@0.6:s=200x100,format=rgba", "-frames:v", "1", p("logo.png")],
        ["-ss", "30", "-i", p("film.mp4"), "-frames:v", "60", "-pix_fmt", "rgb24", p("img%04d.png")],
    ]
    if not cwebp:
        jobs.append(["-ss", "30", "-i", p("film.mp4"), "-frames:v", "1", "-c:v", "libwebp", "-q:v", "80", p("photo.webp")])
    with ThreadPoolExecutor(4) as e:
        list(e.map(lambda j: ff(*j), jobs))
    if cwebp:
        subprocess.run([cwebp, "-quiet", "-q", "80", p("photo.png"), "-o", p("photo.webp")], check=True)
    for n in ("part1.mp4", "part2.mp4"):
        shutil.copy(p("film.mp4"), p(n))
    with open(p("list.txt"), "w") as f:
        f.write("file 'part1.mp4'\nfile 'part2.mp4'\n")
    with open(p("words.srt"), "w") as f:
        f.write("1\n00:00:01,000 --> 00:00:04,000\nHello there\n\n2\n00:00:05,000 --> 00:00:09,000\nA second line\n")


if __name__ == "__main__":
    if sys.argv[1] == "synthetic":
        synthetic(sys.argv[2])
    elif sys.argv[1] == "everyday":
        everyday(*sys.argv[2:])
    elif sys.argv[1] == "films":
        import film_media, small_media
        import sub_media
        small_media.run(film_media.ROUNDS, sys.argv[2])
        sub_media.write(sys.argv[2])
        small_media.run(sub_media.ROUNDS, sys.argv[2])
    else:
        import small_media
        small_media.make(sys.argv[2])
