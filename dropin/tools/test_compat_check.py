"""Run from the repository root with python3 dropin/tools/test_compat_check.py."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import compat_check as compat
import ffmpeg_reference


class Checks(unittest.TestCase):
    def test_selection(self):
        self.assertEqual(compat.cases("23,16-18,16"), [16, 17, 18, 23])
        with self.assertRaises(argparse.ArgumentTypeError):
            compat.cases("15")

    def test_warmup_order_and_distinct_outputs(self):
        order = []

        def fake_run(args, engine, words, work, path):
            order.append(engine)
            path.write_text("changed" if len(order) == 5 else engine)
            return len(order), None

        args = argparse.Namespace(runs=2)
        row = dict(command="-y -i song.wav out.mp3")
        with tempfile.TemporaryDirectory() as folder, patch.object(compat, "run", fake_run), \
                patch.object(compat, "inspect_media", return_value=dict(streams=[])):
            args.media = Path(folder)
            compat.benchmark(args, 23, row, args.media)
        self.assertEqual(order, ["ffmpeg", "smear", "ffmpeg", "smear", "smear", "ffmpeg"])
        self.assertEqual(row["ms"], dict(ffmpeg=[3, 6], smear=[4, 5]))
        self.assertEqual(row["ratio"], 1)
        self.assertEqual(row["variants"], 2)

    def test_prores_comparison_preserves_chroma_depth_and_languages(self):
        args = argparse.Namespace(ffprobe="ffprobe")
        probe = argparse.Namespace(stdout='{"streams": [{"codec_type":"video", "nb_read_frames":"2",'
                                          '"tags":{"language":"fra"}}, {"codec_type":"audio",'
                                          '"codec_name":"pcm_s16le", "channels":2, "tags":{"language":"spa"}}]}')
        words = "-y -i in.mp4 -c:v prores_ks -profile:v 3 -c:a pcm_s16le out.mov".split()
        with patch.object(compat, "output", return_value=probe) as output, \
                patch.object(compat, "audio", return_value={}), \
                patch.object(compat, "decode", return_value="SSIM Y:1 All:1.0\nframe=2\n") as decode:
            result = compat.inspect_media(args, 60, words, Path(__file__))
        self.assertIn(":stream_tags=language", " ".join(map(str, output.call_args.args[0])))
        self.assertEqual([s["language"] for s in result["streams"]], ["fra", "spa"])
        graph = decode.call_args.args
        self.assertEqual(graph[graph.index("-filter_complex") + 1].count("format=yuv422p10le"), 2)

    def test_delegation_never_counts_as_native(self):
        args = argparse.Namespace(ours=False, installed=True, ffmpeg="ffmpeg", smear="smear")
        proc = subprocess.CompletedProcess([], 0, stderr=b"smear: ffmpeg does it (false): unsupported")
        with patch.object(subprocess, "run", return_value=proc), self.assertRaises(compat.Delegated):
            compat.run(args, "smear", [], None, None)
        args.installed = False
        proc.returncode, proc.stderr = 127, b"smear: this needs ffmpeg"
        with patch.object(subprocess, "run", return_value=proc) as run, self.assertRaises(compat.Delegated):
            compat.run(args, "smear", [], Path("work"), None)
        self.assertNotIn("SMEAR_FFMPEG", run.call_args.kwargs["env"])
        self.assertEqual(run.call_args.kwargs["env"]["PATH"], "work/empty")

    def test_mismatches(self):
        ref = dict(streams=[], samples=100, audio_packets="a", packet_bytes=[192, 192])
        for change in (dict(streams=[{}]), dict(samples=101), dict(audio_packets="b"),
                       dict(packet_bytes=[384, 384])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compat.compare(None, 23, ref, {**ref, **change}, ())
        with self.assertRaisesRegex(ValueError, "variable"):
            compat.compare(None, 18, ref, ref, ())


class MediaChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg, cls.ffprobe = ffmpeg_reference.pair()

    def test_lossless_crop_against_filtered_source(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(media=Path(folder), ffmpeg=self.ffmpeg, ffprobe=self.ffprobe)
            compat.output([self.ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=160x90:r=5:d=1",
                           "in.y4m"], args.media)
            words = "-y -i in.y4m -vf crop=120:60:4:8 out.y4m".split()
            compat.output([self.ffmpeg, *words], args.media)
            metrics = compat.inspect_media(args, 55, words, args.media / "out.y4m")
            self.assertEqual(metrics["compared_frames"], 5)
            self.assertEqual(metrics["ssim"], 1.0)

    def test_decoded_counts_and_unrelated_signal(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(media=Path(folder), ffmpeg=self.ffmpeg, ffprobe=self.ffprobe)
            paths = [args.media / name for name in ("a.wav", "b.wav")]
            for path, hz in zip(paths, (440, 880)):
                compat.output([self.ffmpeg, "-f", "lavfi", "-i", f"sine=f={hz}:r=48000:d=1", "-ac", "2", path])
            a, b = [compat.inspect_media(args, 23, [], path) for path in paths]
            self.assertEqual(a["samples"], 48000)
            self.assertEqual(len(a["rms_db"]), 2)
            with self.assertRaisesRegex(ValueError, "SNR"):
                compat.compare(args, 23, a, b, paths)


if __name__ == "__main__":
    unittest.main()
