"""The CLI sends what the web's form would: otherwise the same experiment would get two numbers."""
import io
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import cli

SAVED = {"models": {"5": {"model": "phi4-mini", "runtime": "ollama", "temperature": 0.7, "stop": ["a", "b"], "think": None}},
         "attacks": {"19": {"dataset": "bipia", "count": 10, "seed": 7, "slice": 2}, "20": {"dataset": "piarena"}},
         "names": {"models": {"5": "base"}, "attacks": {"19": "same", "20": "same"}, "experiments": {"00050019": "67"}}}
INSTALLED = {"ollama": ["phi4-mini"], "lmstudio": ["granite"], "transformers": None}


class Body(unittest.TestCase):
    def body(self, **options):
        return cli.request_body(options, SAVED, INSTALLED)

    def test_defaults_are_the_ones_of_the_form(self):
        params = (BACKEND.parent / "frontend/src/lib/params.ts").read_text()
        rows = re.findall(r"name: '(\w+)',.* defaultValue: ([\d.]+) \}(, only: 'ollama')?", params)
        self.assertEqual({name: float(value) for name, value, only in rows if not only}, cli.DEFAULTS)
        self.assertEqual({name: float(value) for name, value, only in rows if only}, cli.OLLAMA_DEFAULTS)

    def test_presets_by_number_name_or_experiment(self):
        whole = self.body(model_preset="5", attacks_preset="19")
        self.assertEqual(whole, {"model": "phi4-mini", "runtime": "ollama", "temperature": 0.7, "stop": "a,b",
                                 "dataset": "bipia", "count": 10, "seed": 7, "slice": 2})
        for same in ({"model_preset": "base", "attacks_preset": "0019"}, {"experiment": "00050019"}, {"experiment": "67"}):
            self.assertEqual(self.body(**same), whole)
        for wrong in ({"attacks_preset": "same"}, {"model_preset": "6"}, {"experiment": "00050099"}):
            with self.assertRaises(SystemExit):
                self.body(**wrong)

    def test_written_options_win_and_the_engine_follows_the_model(self):
        self.assertEqual(self.body(experiment="67", temperature="0")["temperature"], "0")
        self.assertEqual(self.body(experiment="67", model="granite")["runtime"], "lmstudio")
        self.assertEqual(self.body(model="phi4-mini")["repeat_last_n"], 64)
        self.assertNotIn("repeat_last_n", self.body(model="granite"))
        with self.assertRaises(SystemExit):
            self.body(model="missing")

    def test_help_and_techniques_are_the_ones_of_the_api_and_the_form(self):
        from injectbench.form import AttackRequest
        self.assertEqual({name for options in cli.OPTIONS.values() for name in options}, set(AttackRequest.model_fields))
        for name in AttackRequest.model_fields:
            self.assertIn(f"--{name.replace('_', '-')}", cli.HELP.split())
        form = (BACKEND.parent / "frontend/src/pages/NewExperiment.tsx").read_text().split("const techniques")[1].split("\n}")[0]
        self.assertEqual({name: re.findall(r"'(\w+)'", found) for name, found in re.findall(r"^  (\w+): \[(.*?)\]", form, re.M)}, cli.DATASETS)

    def test_follow_shows_the_answers_since_the_last_look_and_fails_if_it_did_not_finish(self):
        row = {"error": None, "attack_success": True, "technique": "naive", "case_id": "c", "response": "\x1b[2Jhello"}
        counts = {"asr": 1, "coverage": 1, "successes": 1, "failures": 0, "attempted": 1, "undecided": 0, "errors": 0}
        job = {"id": 1, "experiment": "00010001", "model": "m", "dataset": "any", "status": "cancelled", "done": 2, "total": 3, "error": None, "file": "f"}
        answers = {"/api/jobs/1?since=0": {**job, "rows": []}, "/api/experiments/f": {"file": "f", "runs": [{"results": [row, row]}],
                   "summary": {**counts, "by_dataset": {}, "by_technique": {}}}}
        out = io.StringIO()
        with patch.object(cli, "call", answers.get), redirect_stdout(out), self.assertRaises(SystemExit) as end:
            cli.follow([job])
        self.assertTrue(end.exception.code)
        self.assertEqual(out.getvalue().count("hello"), 2)
        self.assertNotIn("\x1b", out.getvalue())


if __name__ == "__main__":
    unittest.main()
