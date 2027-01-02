#!/usr/bin/env python3
"""Random parts, entries, streams and forms on random files, compared with ffprobe byte for byte: random_entries.py PROGRAM COUNT SEED FILE..."""
import collections, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
tool, count, seed, files = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../dropin/tools"))
import ffmpeg_reference
_, REAL = ffmpeg_reference.pair()
E = {
    "stream": "index codec_name codec_long_name profile codec_type codec_tag_string codec_tag width height coded_width coded_height has_b_frames sample_aspect_ratio display_aspect_ratio pix_fmt level color_range color_space chroma_location field_order refs is_avc nal_length_size sample_fmt sample_rate channels channel_layout bits_per_sample initial_padding id r_frame_rate avg_frame_rate time_base start_pts start_time duration_ts duration bit_rate max_bit_rate bits_per_raw_sample nb_frames nb_read_packets extradata_size nosuch".split(),
    "stream_tags": "language title handler_name encoder ENCODER DURATION creation_time nosuch".split(), "stream_disposition": "default forced attached_pic dub nosuch".split(),
    "stream_side_data": "side_data_type rotation displaymatrix nosuch".split(),
    "format": "filename nb_streams nb_programs format_name format_long_name start_time duration size bit_rate probe_score nosuch".split(),
    "format_tags": "major_brand title artist encoder comment nosuch".split(),
    "packet": "codec_type stream_index pts pts_time dts dts_time duration duration_time size pos flags nosuch".split(), "packet_side_data": "skip_samples side_data_type nosuch".split(),
    "chapter": "id time_base start start_time end end_time".split(), "chapter_tags": "title nosuch".split(), "disposition": ["default"],
}
FORMS = "default default=nw=1 default=nk=1 default=nk=1:nw=1 csv csv=p=0 csv=s=; csv=nk=0 csv=s=x:p=0 compact compact=nk=1 compact=p=0 json json=c=1 flat ini xml".split()


def command(i):
    r = random.Random(seed * 1000003 + i)
    w = ["-v", r.choice(("error", "quiet", "warning"))]
    for _ in range(r.choice((1, 1, 1, 2))):
        parts = []
        for k in r.sample([k for k in E if not k.startswith("packet") or r.random() < 0.4], r.randint(1, 3)):
            parts.append(k if r.random() < 0.15 else k + "=" + ",".join(r.sample(E[k], r.randint(1, min(5, len(E[k]))))))
        w += ["-show_entries", ":".join(parts)]
    for o, p in (("-show_format", .1), ("-show_streams", .1), ("-show_chapters", .1), ("-count_packets", .1), ("-pretty", .07), ("-unit", .05), ("-sexagesimal", .05), ("-prefix", .04)):
        if r.random() < p: w.append(o)
    if r.random() < 0.4: w += ["-select_streams", r.choice(("v", "a", "s", "v:0", "a:0", "0", "1", "a:1", "V:0"))]
    if r.random() < 0.8: w += ["-of", r.choice(FORMS)]
    w.insert(r.choice((0, len(w))), r.choice(files))
    return w


def one(i):
    w = command(i)
    g = subprocess.run([tool, *w], capture_output=True, env=dict(os.environ, SMEAR_SAY="1", SMEAR_FFPROBE=REAL))
    t = subprocess.run([REAL, *w], capture_output=True)
    ours = b"done by smear" in g.stderr
    said = b"\n".join(l for l in g.stderr.split(b"\n") if not l.startswith(b"smear: "))
    if ours and (g.stdout, g.returncode, said) != (t.stdout, t.returncode, t.stderr):
        return "different", " ".join(w), g.stdout[:300], t.stdout[:300], t.stderr[:200]
    return ("here" if ours else "to ffprobe"), "", "", "", ""


sums = collections.Counter()
with ThreadPoolExecutor(4) as e:
    for what, *more in e.map(one, range(count)):
        sums[what] += 1
        if what == "different": print("DIFFERENT", *more, sep="\n    ")
print(dict(sums))
