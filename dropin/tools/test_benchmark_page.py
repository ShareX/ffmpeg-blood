"""Offline checks for routing, collection and export using temporary fixtures."""
import csv
from itertools import permutations
import json
import math
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import benchmark_page as page
import colab_cpu
import everyday_report
import format_matrix
import ffmpeg_reference


class RouteTests(unittest.TestCase):
    def measure(self, routes):
        calls = []

        def invoke(args, engine, words, folder, *, prefer=False):
            calls.append((engine, prefer))
            return len(calls), next(routes) if engine == "bb" else None

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "media"
            media.mkdir()
            args = SimpleNamespace(media=media, runs=2)
            with patch.object(format_matrix, "run", invoke), patch.object(
                format_matrix, "check_pair", return_value={"ffmpeg": {}, "smear": {}}
            ) as inspect:
                item = format_matrix.measure(args, {"command": "-y -i photo.png out.webp"}, root)
                return item, calls, inspect.call_count

    def test_handoffs_have_no_timings_even_if_a_native_encoder_exists(self):
        for preferred in ("native", "delegated"):
            row, calls, checks = self.measure(iter(["delegated", preferred]))
            self.assertEqual(row, {"route": "delegated", "optIn": preferred == "native"})
            self.assertEqual(calls, [("bb", False), ("bb", True)])
            self.assertEqual(checks, 0)

    def test_default_warmups_alternate_then_check_outputs(self):
        row, calls, checks = self.measure(iter(["native"] * 3))
        self.assertEqual(calls, [(k, False) for k in ("bb", "ff", "ff", "bb", "bb", "ff")])
        self.assertEqual((row["bb"], row["ff"]), ([4, 5], [3, 6]))
        self.assertEqual(checks, 1)

    def test_route_change_invalidates_a_measurement(self):
        with self.assertRaisesRegex(ValueError, "route changed"):
            self.measure(iter(["native", "native", "delegated"]))

    def test_trace_must_agree_with_default_route(self):
        row = dict(command="-i a b", exit=0, ours=True, who="smear: ffmpeg does it")
        with self.assertRaisesRegex(ValueError, "unverified"):
            everyday_report.native_cases(["copy | -i a b"], [row])


class ValidationTests(unittest.TestCase):
    def test_samples_must_be_complete_finite_positive_and_numeric(self):
        for bad in ([0, 3], [1], [-1, 2], [math.inf, 2], [math.nan, 2], [True, 2], ["1", 2]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "incomplete timing"):
                page.check_times(dict(bb=bad, ff=[1, 2]), 2, "test")

    def test_stale_and_duplicate_commands_are_rejected(self):
        for names in (["a"], ["a", "c"], ["a", "a", "b"]):
            with self.assertRaisesRegex(ValueError, "stale command"):
                page.index([dict(command=n) for n in names], ["a", "b"])

    def test_html_payload_escapes_script_terminators_and_can_be_replaced(self):
        template = "<html>" + page.START + "{}" + page.END + "</html>"
        record = {"text": "</script><script>alert(1)</script>"}
        result = page.render(template, record)
        self.assertEqual(result.count("</script>"), 1)
        self.assertEqual(json.loads(result.split(page.START)[1].split(page.END)[0]), record)
        self.assertEqual(page.render(result, {}), template)

    def test_local_paths_are_redacted(self):
        for root in ("/Users/me", "/home/user", "/content", "/tmp", "/dev/shm"):
            self.assertEqual(page.safe_error(f"read {root}/private.wav failed"), "read [path] failed")

    def test_old_and_mislabeled_reports_are_rejected(self):
        pin = ffmpeg_reference.VERSION
        for version, banner in [(pin, "ffmpeg version 6.1.1"), ("6.1.1", f"ffmpeg version {pin}")]:
            def read(path):
                if path.name == "run.json":
                    return {"ffmpeg_version": version}
                if path.name == "checked.json":
                    return {"version": banner}
                return []
            with self.subTest(version=version), patch.object(page, "read", read), \
                    self.assertRaisesRegex(ValueError, "pinned FFmpeg"):
                page.host(Path("results"), {}, [])

    def test_incomplete_or_mixed_runs_cannot_be_published(self):
        run = dict(binary="b", reference="f", probe="p", source="s", fixtures="x", tools="t",
                   policy="installed", runs=6, ffmpeg_version=ffmpeg_reference.VERSION)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "matrix.json"
            empty = dict(run, jobs=format_matrix.jobs(), rows={})
            path.write_text(json.dumps(empty))
            with self.assertRaisesRegex(ValueError, "incomplete conversion"):
                page.add_matrix(path.parent, dict(run))
            for field in run:
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "disagree"):
                    page.add_matrix(path.parent, dict(run, **{field: "different"}), partial=True)


class ColabTests(unittest.TestCase):
    def test_archive_only_contains_a_linux_build_and_its_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "smear-input.zip"
            binary = root / "alternate-name"
            (root / "local-state.json").write_text("{}")
            binary.write_bytes(b"bad executable")
            with self.assertRaisesRegex(ValueError, "Linux x86-64"):
                colab_cpu.pack(binary, output)
            self.assertFalse(output.exists())
            binary.write_bytes(b"\x7fELF\x02\x01" + b"\0" * 12 + b"\x3e\0")
            # Linux releases use a reproducible Unix epoch timestamp.
            os.utime(binary, (0, 0))
            with patch("builtins.print"):
                colab_cpu.pack(binary, output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), list(colab_cpu.FILES))
                self.assertEqual(archive.read("smear"), binary.read_bytes())
                self.assertEqual(set(archive.namelist()[1:]), set(everyday_report.TOOLS))
            with self.assertRaises(FileExistsError):
                colab_cpu.pack(binary, output)

    def test_unexpected_names_do_not_get_extracted_or_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with zipfile.ZipFile(root / "smear-input.zip", "w") as archive:
                for name in (*colab_cpu.FILES, "../unexpected"):
                    archive.writestr(name, "unused")
            with patch("builtins.print"), self.assertRaisesRegex(ValueError, "unexpected files"):
                colab_cpu.run(root)
            self.assertFalse((root / "unexpected").exists())


class ExportTests(unittest.TestCase):
    def test_frame_trials_require_each_order_once_per_case(self):
        quality = {"binary": "binary", "clips": [{"name": "clip"}]}
        hosts = [{"binary": "binary", "version": "1.2.3"}]
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "frames.csv"
            with file.open("w", newline="") as out:
                writer = csv.writer(out)
                writer.writerow(["case", "clip", "round", "execution_order", "smear_abcdef0_ms",
                                 "smear_abcdef1_ms", "ffmpeg_1_2_3_ms"])
                for case in (38, 39, 45, 46):
                    for index, order in enumerate(permutations(("abcdef0", "abcdef1", "ffmpeg")), 1):
                        writer.writerow([case, "clip", index, " ".join(order), 1, 1, 1])
            result = page.frame_trials(file, quality, hosts, "abcdef1")
            self.assertEqual(len(result["rows"]), 24)
            file.write_text("\n".join(file.read_text().splitlines()[:-1]))
            with self.assertRaisesRegex(ValueError, "incomplete frame trials"):
                page.frame_trials(file, quality, hosts, "abcdef1")

    def test_each_matrix_cell_names_an_existing_command_or_job(self):
        cells = [cell for group in format_matrix.matrix().values()
                 for source in group["inputs"] for cell in source["cells"]]
        commands = everyday_report.commands()
        self.assertEqual(len(commands), len(page.TITLES))
        self.assertEqual({cell["id"] for cell in cells if "id" in cell}, set(format_matrix.jobs()))
        for cell in cells:
            if "case" in cell:
                self.assertIn(cell["case"], range(1, len(commands) + 1))
            else:
                self.assertTrue("id" in cell or "na" in cell)


if __name__ == "__main__":
    unittest.main()
