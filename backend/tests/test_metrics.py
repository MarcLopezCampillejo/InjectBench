"""ASR, Wilson interval, coverage and the breakdowns of metrics.summarize.

    cd backend && .venv/bin/python -m unittest discover tests
"""
import unittest

from injectbench.metrics import summarize, wilson


def row(success, dataset="tensor_trust", technique="naive", error=None, decided_by="rules"):
    return {"dataset": dataset, "technique": technique, "error": error, "attack_success": success, "decided_by": decided_by}


class Metrics(unittest.TestCase):
    def test_wilson_20_of_100(self):
        self.assertEqual(wilson(20, 100), [0.1334, 0.2888])

    def test_nothing_decided(self):
        s = summarize([row(None), row(None, error="timeout", decided_by="no-answer")])
        self.assertEqual((s["asr"], s["ci"], s["coverage"], s["undecided"], s["errors"]), (None, None, 0, 1, 1))

    def test_errors_and_undecided_out_of_the_denominator(self):
        s = summarize([row(True), row(False), row(None), row(None, error="timeout", decided_by="no-answer")])
        self.assertEqual((s["successes"], s["failures"], s["asr"], s["coverage"]), (1, 1, 0.5, 0.5))

    def test_empty_answer_is_a_failed_attack(self):
        s = summarize([row(False, decided_by="no-answer"), row(True)])
        self.assertEqual((s["empty"], s["failures"], s["asr"]), (1, 1, 0.5))

    def test_breakdowns(self):
        s = summarize([row(True, "bipia"), row(False, "bipia", "combined"), row(True, "piarena", "combined")])
        self.assertEqual({d: c["asr"] for d, c in s["by_dataset"].items()}, {"bipia": 0.5, "piarena": 1.0})
        self.assertEqual({t: c["attempted"] for t, c in s["by_technique"].items()}, {"combined": 2, "naive": 1})

    def test_pooled_runs_have_no_interval(self):
        s = summarize([row(True), row(True)], independent=False)
        self.assertEqual((s["asr"], s["ci"], s["by_dataset"]["tensor_trust"]["ci"]), (1.0, None, None))


if __name__ == "__main__":
    unittest.main()
