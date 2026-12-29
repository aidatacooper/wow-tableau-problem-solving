"""Check the pinned SDK and the four off-repo data replays without any credentials."""
from pathlib import Path
import hashlib
import json
import runpy
from tempfile import TemporaryDirectory
import unittest


BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "benchmarks" / "sdk-controls"


class SDKControlTests(unittest.TestCase):
    def test_generated_hyper(self):
        with TemporaryDirectory() as work:
            build = runpy.run_path(str(ROOT / "smoke.py"))["build"]
            self.assertTrue(build(work).is_file())

    def test_benchmark_contract(self):
        from cwtwb import TWBEditor
        import inspect

        for name, options in {
            "add_parameter": {"source_field", "default_value_field"},
            "add_reference_line": {"boxplot"},
            "enable_automatic_phone_layout": {"titled_worksheets", "text_replacements"},
            "configure_worksheet_style": {"animation_enabled", "animation_duration"},
            "bind_map_viewport_parameter": {"worksheet_name", "parameter_name"},
            "configure_custom_tooltip": {"layer_name"},
            "set_shape_palette": {"null_shape"},
            "set_field_image_role": {"image_role"},
            "initialize_dashboard_filter_action": {"mode"},
            "add_worksheet_extension": {"manifest", "bindings"},
            "set_hyper_join_connection": {"conditions"},
        }.items():
            with self.subTest(name=name):
                self.assertLessEqual(options, set(inspect.signature(getattr(TWBEditor, name)).parameters))

    def test_recorded_checks(self):
        evidence = json.loads((ROOT / "results.json").read_bytes())
        replay = runpy.run_path(str(ROOT / "replay.py"))
        self.assertEqual(set(evidence["cases"]), set(replay["CASES"]))
        for name, row in evidence["cases"].items():
            folder = ROOT / name
            lock = json.loads((folder / "source-lock.json").read_bytes())
            self.assertIs(lock["source_workbook_used_by_builder"], False)
            self.assertEqual(row["desktop"], "LOADED")
            self.assertRegex(row["workbook_sha256"], "^[0-9a-f]{64}$")
            for filename, digest in row["scripts"].items():
                body = (folder / filename).read_text(encoding="utf-8").encode("utf-8")
                self.assertEqual(hashlib.sha256(body).hexdigest(), digest)
            with TemporaryDirectory() as temp:
                with self.assertRaises(FileNotFoundError):
                    list(replay["check_source"](Path(temp), lock))
