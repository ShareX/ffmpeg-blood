"""Local and CI checks for reference selection. No network or FFmpeg required."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import ffmpeg_reference as ref


class ReferenceTests(unittest.TestCase):
    def test_archive_must_match_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ref, "PREFIX", Path(tmp) / "ref"):
            def fetch(cmd, **kwargs):
                self.assertEqual(cmd[-1], ref.SOURCE)
                self.assertIn(f"ffmpeg-{ref.VERSION}.tar.xz", cmd[-1])
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"wrong archive")

            with patch.object(subprocess, "run", side_effect=fetch) as command:
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    ref.build(1)
                command.assert_called_once()
            self.assertFalse(ref.PREFIX.exists())

    def test_check_never_fetches_or_upgrades(self):
        with patch.object(shutil, "which", return_value=None), patch.object(subprocess, "run") as command:
            with self.assertRaisesRegex(SystemExit, "missing"):
                ref.pair()
            command.assert_not_called()

    def test_wrong_tool_old_new_and_nightly_are_refused(self):
        for banner in ["", "ffprobe version " + ref.VERSION, "ffmpeg version 6.1.1",
                       "ffmpeg version 99.1", "ffmpeg version " + ref.VERSION + "-git"]:
            with self.subTest(banner=banner), patch.object(subprocess, "check_output", return_value=banner):
                with self.assertRaisesRegex(ValueError, "expected ffmpeg"):
                    ref.verify("ffmpeg", sys.executable)

    def test_mixed_versions_are_rejected_before_creating_a_report(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "result"
            with patch.object(subprocess, "check_output",
                              side_effect=[f"ffmpeg version {ref.VERSION} Copyright", "ffprobe version 6.1.1"]):
                import everyday_report
                args = [str(root / "everyday_report.py"), sys.executable, temp, str(report),
                        "--ffmpeg", sys.executable, "--ffprobe", sys.executable]
                with patch.object(sys, "argv", args), self.assertRaisesRegex(SystemExit, "expected ffprobe"):
                    everyday_report.main()
            self.assertFalse(report.exists())

    @unittest.skipUnless(os.name == "posix", "scaler measurements use POSIX resource accounting")
    def test_scaler_reports_no_quality_match_and_rejects_stale_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cmd = [sys.executable, ref.ROOT / "libs/scale/bench/report.py", temp]
            metadata = dict(ffmpeg_version=ref.VERSION, clip="clip", format="yuv420p",
                            a=[1280, 720], b=[1920, 1080], filter="lanczos")
            quality = dict(metadata, use="check", results={"bbscale": {"psnr": 45}, "scale accurate": {"psnr": 43}})
            timings = [dict(metadata, command=name, frames=4, table="pipe", seconds=[0.1])
                       for name in ("bbscale", f"{ref.VERSION} scale threads 4 parts 1")]
            (folder / "speed.json").write_text(json.dumps(timings))
            scores = folder / "quality.json"
            scores.write_text(json.dumps([quality]))
            report = subprocess.run(cmd, capture_output=True, text=True, check=True)
            self.assertIn("same quality (no matches)", report.stdout)
            scores.write_text(json.dumps([dict(quality, ffmpeg_version="older")]))
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Expected quality results", bad.stderr)

    @unittest.skipUnless(os.name == "posix", "uses executable shell fixtures")
    def test_subprocesses_and_environment_use_the_same_tools(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(ref, "PREFIX", Path(temp) / "local"):
            folder = ref.PREFIX / "bin"
            folder.mkdir(parents=True)
            for name in ref.TOOLS:
                exe = folder / name
                exe.write_text(f"#!/bin/sh\necho '{name} version {ref.VERSION}'\n")
                exe.chmod(0o755)
            with patch.dict(os.environ, {"PATH": "", "FFMPEG": "", "FFPROBE": ""}), \
                    patch.object(sys, "argv", ["ffmpeg_reference.py", "run", "test", "--option"]), \
                    patch.object(os, "execvpe") as execute:
                ref.main()
            program, args, env = execute.call_args.args
            self.assertEqual((program, args), ("test", ["test", "--option"]))
            for name in ref.TOOLS:
                self.assertEqual(env[name.upper()], str(folder / name))
                self.assertEqual(shutil.which(name, path=env["PATH"]), env[name.upper()])


    @unittest.skipUnless(os.name == "posix", "uses executable shell fixtures")
    def test_mac_benchmark_rejects_an_old_candidate_and_a_mixed_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "with spaces"
            folder.mkdir()
            for name in (*ref.TOOLS, "old"):
                banner = "ffmpeg version 6.1" if name == "old" else f"{name} version {ref.VERSION}"
                exe = folder / name
                exe.write_text(f"#!/bin/sh\necho '{banner}'\n")
                exe.chmod(0o755)
            cmd = [sys.executable, ref.ROOT / "scripts" / "bench.py", "commands"]
            env = dict(os.environ, HOME=temp, FFMPEG=str(folder / "ffmpeg"),
                       FFPROBE=str(folder / "ffprobe"), FFMPEG_BREW=str(folder / "old"), B1="1sw")
            base = subprocess.run(cmd, capture_output=True, text=True, env=env, check=True)
            self.assertIn(str(folder / "ffmpeg"), base.stdout)
            for values, tool in [({"B1": "1sw_brew"}, "ffmpeg"), ({"FFPROBE": env["FFMPEG_BREW"]}, "ffprobe")]:
                wrong = subprocess.run(cmd, capture_output=True, text=True, env=dict(env, **values))
                self.assertNotEqual(wrong.returncode, 0)
                self.assertIn(f"expected {tool} {ref.VERSION}", wrong.stderr)

    @unittest.skipUnless(os.name == "posix", "uses executable shell fixtures")
    def test_probe_and_hevc_reject_a_wrong_release_before_reading_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            old = Path(temp) / "ffmpeg"
            old.write_text("#!/bin/sh\necho 'ffmpeg version 6.1'\n")
            old.chmod(0o755)
            env = dict(os.environ, FFMPEG=str(old))
            for script, args in [
                ("probe/tools/check_layout.py", ["missing"]),
                ("probe/tools/time.py", ["missing", "1", "out"]),
                ("libs/hevcenc/tools/bench.py", ["out", "points", "input", "--cases", "x265"]),
                ("libs/hevcenc/tools/opponent.py", ["out", "input"]),
            ]:
                with self.subTest(script=script):
                    result = subprocess.run([sys.executable, "-I", ref.ROOT / script, *args],
                                            cwd=temp, env=env, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"expected ffmpeg {ref.VERSION}", result.stderr)
                    self.assertFalse((Path(temp) / "out").exists())

if __name__ == "__main__":
    unittest.main()
