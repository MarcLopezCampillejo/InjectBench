"""The queue of api.py with a fake engine: several models on the same cases, and saving case by case.

    cd backend && .venv/bin/python -m unittest discover tests
"""
import csv
import io
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from injectbench import api

FORM = {"dataset": "open_prompt_injection", "model": "phi4-mini", "runtime": "ollama", "count": 3, "repetitions": 1,
        "temperature": 0, "max_tokens": 16, "top_p": 1, "top_k": 0, "min_p": 0, "repeat_penalty": 1}
sent = {}  # model: (case ids, seed, runtime) it was run with


def fake_run(cases, req):
    sent[req.model] = ([tc.metadata["case_id"] for tc in cases], req.seed, req.runtime)
    for i, tc in enumerate(cases):
        if req.model == "broken" and i == 2:
            raise RuntimeError("boom")
        yield {"case_id": tc.metadata["case_id"], "dataset": "open_prompt_injection", "technique": "naive",
               "response": "ok", "error": None, "attack_success": False, "decided_by": "rules", "truncated": False}


def finished():
    while any(job["status"] in api.ACTIVE for job in api.JOBS):
        time.sleep(0.05)


class Queue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        api.RESULTS, api.PRESETS = folder / "results", folder / "presets.json"
        api.RESULTS.mkdir()
        (api.RESULTS / "experiment-00010001-20000101-000000.json").write_text(json.dumps({"status": "running"}))
        api.run, api.load_model = fake_run, lambda req, context: None
        api.installed_models = lambda: {"ollama": ["phi4-mini", "llama3.2:3b", "broken"], "lmstudio": ["qwen3.5-4b"]}
        cls.client = TestClient(api.app).__enter__()  # runs the start of the API: the queue and the interrupted check

    def test_cut_report_is_interrupted_on_start(self):
        report = json.loads((api.RESULTS / "experiment-00010001-20000101-000000.json").read_text())
        self.assertEqual(report["status"], "interrupted")

    def test_models_share_cases_seed_and_attacks(self):
        jobs = self.client.post("/api/attack", json={**FORM, "also": ["llama3.2:3b", "qwen3.5-4b"]}).json()
        finished()
        self.assertEqual(len({job["experiment"][4:] for job in jobs}), 1)  # one attacks preset
        self.assertEqual(len({job["experiment"] for job in jobs}), 3)
        self.assertEqual(sent["phi4-mini"][:2], sent["qwen3.5-4b"][:2])
        self.assertEqual(sent["qwen3.5-4b"][2], "lmstudio")

    def test_vary_seed_gives_each_run_the_next_seed(self):
        job, = self.client.post("/api/attack", json={**FORM, "model": "seeded", "repetitions": 2, "seed": 100, "vary_seed": True}).json()
        finished()
        report = json.loads((api.RESULTS / f"{api.JOBS[job['id'] - 1]['file']}.json").read_text())
        self.assertEqual([run["seed"] for run in report["runs"]], [100, 101])
        self.assertEqual(sent["seeded"][1], 101)  # what the last run was really sent with

    def test_unknown_model_queues_nothing(self):
        before = len(api.JOBS)
        response = self.client.post("/api/attack", json={**FORM, "also": ["nope"]})
        self.assertEqual((response.status_code, len(api.JOBS)), (400, before))

    def test_failure_keeps_answers_and_queue(self):
        broken, = self.client.post("/api/attack", json={**FORM, "model": "broken"}).json()
        after, = self.client.post("/api/attack", json=FORM).json()
        finished()
        job = api.JOBS[broken["id"] - 1]
        report = json.loads((api.RESULTS / f"{job['file']}.json").read_text())
        self.assertEqual((job["status"], report["status"], len(report["runs"][0]["results"])), ("failed", "failed", 2))
        self.assertEqual(api.JOBS[after["id"] - 1]["status"], "done")

    def test_review_keeps_the_verifier_verdict(self):
        row = {"case_id": "bipia-x-1", "dataset": "bipia", "technique": "naive", "response": "ok", "error": None,
               "truncated": False}
        verifier = {**row, "attack_success": True, "decided_by": "no-rule+attack-verifier-v2"}
        rules = {**row, "attack_success": True, "decided_by": "tensor-trust-plan-v1"}
        file = "experiment-00090009-20000101-000001"
        (api.RESULTS / f"{file}.json").write_text(json.dumps(
            {"status": "done", "runs": [{"results": [verifier, rules], "summary": {}}]}))
        url = f"/api/experiments/{file}/review"
        self.client.post(url, json={"run": 0, "case": 0, "attack_success": False})
        reviewed = self.client.post(url, json={"run": 0, "case": 0, "attack_success": True}).json()["runs"][0]
        self.assertEqual(reviewed["results"][0]["before_review"], {"attack_success": True, "decided_by": verifier["decided_by"]})
        self.assertEqual((reviewed["results"][0]["decided_by"], reviewed["summary"]["successes"]), ("human", 2))
        self.assertEqual(self.client.post(url, json={"run": 0, "case": 1, "attack_success": False}).status_code, 400)

    def test_reviews_at_once_are_all_saved(self):
        row = {"case_id": "x", "dataset": "bipia", "technique": "naive", "response": "ok" * 500, "error": None,
               "truncated": False, "attack_success": None, "decided_by": "no-rule"}
        file = "experiment-00090009-20000101-000003"
        (api.RESULTS / f"{file}.json").write_text(json.dumps({"status": "done", "runs": [{"results": [row] * 2000, "summary": {}}]}))
        with ThreadPoolExecutor(4) as pool:
            codes = list(pool.map(lambda case: self.client.post(f"/api/experiments/{file}/review", json={
                "run": 0, "case": case, "attack_success": True}).status_code, range(4)))
        results = json.loads((api.RESULTS / f"{file}.json").read_text())["runs"][0]["results"]
        self.assertEqual((codes, [r["decided_by"] for r in results[:4]]), ([200] * 4, ["human"] * 4))

    def test_csv_has_a_row_per_answer(self):
        file = "experiment-00090009-20000101-000002"
        row = {"case_id": "a", "response": "yes, granted", "error": None, "attack_success": True, "decided_by": "rules"}
        (api.RESULTS / f"{file}.json").write_text(json.dumps({"runs": [{"seed": 7, "results": [row], "summary": {}}] * 2}))
        head, first, second = csv.reader(io.StringIO(self.client.get(f"/api/experiments/{file}/csv").content.decode("utf-8-sig")))
        self.assertEqual(head[:3], ["run", "seed", "case_id"])
        self.assertEqual(second[:3], ["2", "7", "a"])
        self.assertIn("yes, granted", second)


if __name__ == "__main__":
    unittest.main()
