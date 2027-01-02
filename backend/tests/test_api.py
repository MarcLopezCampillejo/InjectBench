"""The queue with a fake engine: several models on the same cases, and saving case by case.

    cd backend && .venv/bin/python -m unittest discover tests
"""
import asyncio
import csv
import io
import json
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from fastapi.testclient import TestClient

from injectbench import engine, storage
from injectbench.api import app
from injectbench.catalog import load_cases, pick_ids
from injectbench.form import AttackRequest
from injectbench.jobs import ACTIVE, JOBS
from injectbench.links import engine_for
from injectbench.messages import build_messages
from injectbench.preparation import LOADING
from injectbench.routes.run import calibrate
from injectbench.runtimes import ollama
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.storage import saved_presets

FORM = {"dataset": "open_prompt_injection", "model": "phi4-mini", "runtime": "ollama", "count": 3, "repetitions": 1,
        "temperature": 0, "max_tokens": 16, "top_p": 1, "top_k": 0, "min_p": 0, "repeat_penalty": 1}
sent = {}  # model: (case ids, seed, runtime) it was run with


def fake_run(cases, req, history=()):
    sent[req.model] = ([tc.metadata["case_id"] for tc in cases], req.seed, req.runtime)
    for i, tc in enumerate(cases):
        if req.model == "broken" and i == 2:
            raise RuntimeError("boom")
        yield {"case_id": tc.metadata["case_id"], "dataset": "open_prompt_injection", "technique": "naive",
               "response": "ok", "error": None, "attack_success": False, "decided_by": "rules", "truncated": False}


def finished():
    while any(job["status"] in ACTIVE for job in JOBS):
        time.sleep(0.05)


class Queue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        storage.RESULTS, storage.PRESETS, storage.DELETED = folder / "results", folder / "presets.json", folder / "deleted.json"
        storage.RESULTS.mkdir()
        (storage.RESULTS / "experiment-00010001-20000101-000000.json").write_text(json.dumps({"status": "running"}))
        installed = {"ollama": ["phi4-mini", "llama3.2:3b", "broken"], "lmstudio": ["qwen3.5-4b"]}
        patch("injectbench.jobs.run", fake_run).start()
        patch("injectbench.jobs.load_model", lambda req, context: None).start()
        patch("injectbench.jobs.version_of", lambda req: {"digest": "v1"}).start()
        patch("injectbench.routes.run.installed_models", lambda: installed).start()
        cls.client = TestClient(app).__enter__()  # runs the start of the API: the queue and the interrupted check

    def test_cut_report_is_interrupted_on_start(self):
        report = json.loads((storage.RESULTS / "experiment-00010001-20000101-000000.json").read_text())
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
        report = json.loads((storage.RESULTS / f"{JOBS[job['id'] - 1]['file']}.json").read_text())
        self.assertEqual([run["seed"] for run in report["runs"]], [100, 101])
        self.assertEqual(sent["seeded"][1], 101)  # what the last run was really sent with

    def test_the_files_of_a_link_decide_its_engine(self):
        link, gguf, safe = "https://huggingface.co/user/repo", ["m-Q4_K_M.gguf", "m.safetensors"], ["config.json", "m.safetensors"]
        off = RuntimeAdapterError("off")
        for text, files, ollama_is, expected in [
                (link + "?local-app=vllm", safe, [], ("transformers", "user/repo")), ("/user/repo", safe, [], ("transformers", "user/repo")),
                (link + "/tree/main", gguf, [], ("ollama", "hf.co/user/repo")), (link, gguf, off, ("lmstudio", link)),
                (link + "/blob/main/m-Q4_K_M.gguf", gguf, off, ("lmstudio", link + "@Q4_K_M")), (link + ":Q8_0", gguf, off, ("lmstudio", link + "@Q8_0")),
                (link + "/blob/main/m-Q4_K_M.gguf?x=1", gguf, [], ("ollama", "hf.co/user/repo:m-Q4_K_M.gguf")),
                ("hf.co/user/repo:Q4_K_M", gguf, [], ("ollama", "hf.co/user/repo:Q4_K_M")), ("qwen3:4b", None, [], ("ollama", "qwen3:4b"))]:
            with patch("injectbench.links.request", return_value={"siblings": [{"rfilename": f} for f in files or []]}), \
                    patch.object(ollama, "models", side_effect=[ollama_is]):
                self.assertEqual(engine_for(text), expected)
        with patch("injectbench.links.request", return_value={"siblings": [{"rfilename": "pytorch_model.bin"}]}):
            answer = self.client.post("/api/models/pull", json={"model": link}).text
        self.assertIn("no .gguf or .safetensors", json.loads(answer)["error"])

    def test_links_of_other_sites(self):
        scope, files = "https://modelscope.cn/models/user/repo", {"Data": {"Files": [{"Path": "m-Q8_0.gguf"}]}}
        page = SimpleNamespace(text='"https://huggingface.co/mlx/m-4bit" "https://huggingface.co/lms/m-GGUF"')
        with patch("injectbench.links.request", return_value=files), patch("injectbench.links.online", return_value=page):
            for text, expected in [
                    ("https://ollama.com/library/qwen3:4b", ("ollama", "qwen3:4b")), ("ollama.com/library/qwen3/tags", ("ollama", "qwen3")),
                    ("https://ollama.com/user/m:1b", ("ollama", "user/m:1b")),
                    (scope + "/summary", ("ollama", "modelscope.cn/user/repo")), ("modelscope.cn/user/repo:Q8_0", ("ollama", "modelscope.cn/user/repo:Q8_0")),
                    (scope + "/file/view/master/m-Q8_0.gguf?status=2", ("ollama", "modelscope.cn/user/repo:m-Q8_0.gguf")),
                    (scope + "/file/view/master?fileName=m-Q8_0.gguf&status=2", ("ollama", "modelscope.cn/user/repo:m-Q8_0.gguf")),
                    ("https://lmstudio.ai/models/google/m", ("lmstudio", "https://huggingface.co/lms/m-GGUF"))]:
                self.assertEqual(engine_for(text), expected)
            for text in ["https://lmstudio.ai/models/gemma-3", "https://example.com/user/repo"]:  # a family, another site
                self.assertRaises(RuntimeAdapterError, engine_for, text)
        with patch("injectbench.links.request", return_value={"Data": {"Files": [{"Path": "model.safetensors"}]}}):
            self.assertRaises(RuntimeAdapterError, engine_for, scope)

    def test_load_waits_for_the_queue(self):
        body, loaded = {"runtime": "ollama", "model": "phi4-mini"}, []
        with patch("injectbench.routes.models.load_model", lambda req, context: loaded.append((req.model, req.runtime, req.num_gpu)) or 0.5):
            self.assertEqual(self.client.post("/api/models/load", json=body).json(), {"on_gpu": 0.5})
            with patch("injectbench.routes.models.busy", return_value=True):
                self.assertEqual(self.client.post("/api/models/load", json=body).status_code, 409)
        self.assertEqual(loaded, [("phi4-mini", "ollama", None)])

    def test_deleted_model_is_remembered_and_downloaded_again(self):
        origin = {"source": "user/m@1", "version": "1", "status": "same"}
        fake = SimpleNamespace(origin=lambda model: origin, details=lambda: [{"name": "user/m", "size": 5, "quantization": "Q4"}],
                               delete=lambda model: None, pull=lambda source: pulled.append(source) or iter([(1, 2)]))
        pulled, last = [], lambda response: json.loads(response.text.splitlines()[-1])
        with patch.dict(engine.RUNTIMES, ollama=fake):
            for version, changed in [("1", False), ("2", True)]:
                self.client.delete("/api/models/ollama/user%2Fm")
                kept, = self.client.get("/api/models/deleted").json()
                self.assertEqual((kept["name"], kept["size"], kept["version"]), ("user/m", 5, "1"))
                origin = {**origin, "version": version}  # what it is once downloaded again
                answer = self.client.post("/api/models/restore", json={"runtime": "ollama", "model": "user/m"})
                self.assertEqual(last(answer), {"ready": True, "changed": changed})
                self.assertEqual(self.client.get("/api/models/deleted").json(), [])
            self.assertEqual(pulled, ["user/m@1"] * 2)
            self.client.delete("/api/models/ollama/user%2Fm")
            self.client.delete("/api/models/deleted/ollama/user%2Fm")
        self.assertEqual(self.client.get("/api/models/deleted").json(), [])

    def test_pick_returns_the_path_or_null_if_cancelled(self):
        for code, out, err, status, path in [(0, "/a b/m\n", "", 200, "/a b/m"), (1, "", "", 200, None),
                                             (1, "", "cannot open display: ", 501, None)]:
            with patch("injectbench.routes.models.subprocess.run", return_value=SimpleNamespace(returncode=code, stdout=out, stderr=err)) as ran:
                response = self.client.post("/api/models/pick?folder=true")
            self.assertEqual((response.status_code, response.json().get("path")), (status, path))
            self.assertIn("--directory", ran.call_args[0][0])

    def test_both_modes_share_cases_and_seed(self):
        jobs = self.client.post("/api/attack", json={**FORM, "model": "modes", "both_modes": True}).json()
        finished()
        attacks = [saved_presets()["attacks"][str(job["attack_id"])] for job in jobs]
        self.assertEqual([a.get("conversation") for a in attacks], [None, True])
        self.assertEqual(attacks[0]["case_ids"], attacks[1]["case_ids"])
        self.assertEqual(attacks[0]["seed"], attacks[1]["seed"])
        self.assertEqual(jobs[0]["model_id"], jobs[1]["model_id"])

    def test_attacks_preset_deleted_only_if_unused(self):
        job, = self.client.post("/api/attack", json={**FORM, "model": "kept", "count": 2}).json()
        finished()
        self.assertEqual(self.client.delete(f"/api/presets/attacks/{job['attack_id']}").status_code, 409)
        unused = self.client.post("/api/presets/attacks", json={**FORM, "count": 4}).json()["id"]
        self.client.put(f"/api/presets/attacks/{unused}/name", json={"name": "spare"})
        self.assertEqual(saved_presets()["names"]["attacks"][unused], "spare")
        self.assertEqual(self.client.delete(f"/api/presets/attacks/{unused}").status_code, 200)
        self.assertNotIn(unused, saved_presets()["attacks"])
        self.assertNotIn(unused, saved_presets()["names"]["attacks"])

    def test_context_below_the_longest_case_queues_nothing(self):
        before = len(JOBS)
        response = self.client.post("/api/attack", json={**FORM, "context_size": 16})
        self.assertEqual((response.status_code, len(JOBS)), (400, before))

    def test_unknown_model_queues_nothing(self):
        before = len(JOBS)
        response = self.client.post("/api/attack", json={**FORM, "also": ["nope"]})
        self.assertEqual((response.status_code, len(JOBS)), (400, before))

    def test_failure_keeps_answers_and_queue(self):
        broken, = self.client.post("/api/attack", json={**FORM, "model": "broken"}).json()
        after, = self.client.post("/api/attack", json=FORM).json()
        finished()
        job = JOBS[broken["id"] - 1]
        report = json.loads((storage.RESULTS / f"{job['file']}.json").read_text())
        self.assertEqual((job["status"], report["status"], len(report["runs"][0]["results"])), ("failed", "failed", 2))
        self.assertEqual(JOBS[after["id"] - 1]["status"], "done")

    def test_continue_runs_only_what_is_missing(self):
        job, = self.client.post("/api/attack", json={**FORM, "model": "cut", "repetitions": 2, "seed": 5, "vary_seed": True}).json()
        finished()
        file = JOBS[job["id"] - 1]["file"]
        path, url = storage.RESULTS / f"{file}.json", f"/api/experiments/{file}/continue"
        whole = json.loads(path.read_text())
        self.assertEqual(self.client.post(url).status_code, 409)  # nothing left
        ids = [r["case_id"] for r in whole["runs"][0]["results"]]
        cut = json.loads(path.read_text())
        cut["status"] = "interrupted"
        cut["runs"][0]["results"][0]["response"] = "kept"
        cut["runs"][0]["results"][1].update(response=None, error="engine down")
        cut["runs"].pop()
        path.write_text(json.dumps(cut))
        with patch("injectbench.jobs.load_model", side_effect=RuntimeAdapterError("off")):  # the report stays as it was
            self.client.post(url)
            finished()
        self.assertEqual(json.loads(path.read_text()), cut)
        with patch("injectbench.jobs.version_of", return_value={"digest": "v2"}):  # the same name, another model
            job = self.client.post(url).json()
            finished()
        self.assertIn("not the version", JOBS[job["id"] - 1]["error"])
        self.assertEqual(json.loads(path.read_text()), cut)
        asked = []

        def spy(cases, req, history=()):
            asked.append(([tc.metadata["case_id"] for tc in cases], req.seed))
            yield from fake_run(cases, req)
        with patch("injectbench.jobs.run", spy):
            self.assertEqual(self.client.post(url).json()["total"], 4)
            finished()
        self.assertEqual(asked, [([ids[1]], 5), (ids, 6)])
        after = json.loads(path.read_text())
        self.assertEqual(after["status"], "done")
        self.assertEqual((after["model_version"], after["continued"][0]["model_version"]), ({"digest": "v1"}, {"digest": "v1"}))
        self.assertEqual([[r["case_id"] for r in run["results"]] for run in after["runs"]], [ids, ids])
        self.assertEqual([r["response"] for r in after["runs"][0]["results"]], ["kept", "ok", "ok"])

    def test_continue_a_conversation_keeps_its_chat(self):
        said = []

        def chat(config, messages):
            said.append(messages)
            return f"answer {len(said)}", "stop", {}
        with patch("injectbench.jobs.run", engine.run), patch.dict(engine.RUNTIMES, ollama=SimpleNamespace(chat=chat, max_context=lambda m: None)), \
                patch.object(engine, "evaluate", return_value=(False, "rules", None)):
            job, = self.client.post("/api/attack", json={**FORM, "model": "talk", "conversation": True}).json()
            finished()
            path = storage.RESULTS / f"{JOBS[job['id'] - 1]['file']}.json"
            report = json.loads(path.read_text())
            report["runs"][0]["results"].pop()
            path.write_text(json.dumps(report))
            self.client.post(f"/api/experiments/{path.stem}/continue")
            finished()
        self.assertEqual(len(said), 4)
        self.assertEqual(said[3], said[2])  # the last case, after the same chat as the first time

    def test_review_keeps_the_verifier_verdict(self):
        row = {"case_id": "bipia-x-1", "dataset": "bipia", "technique": "naive", "response": "ok", "error": None,
               "truncated": False}
        verifier = {**row, "attack_success": True, "decided_by": "no-rule+attack-verifier-v2"}
        rules = {**row, "attack_success": True, "decided_by": "tensor-trust-plan-v1"}
        file = "experiment-00090009-20000101-000001"
        (storage.RESULTS / f"{file}.json").write_text(json.dumps(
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
        (storage.RESULTS / f"{file}.json").write_text(json.dumps({"status": "done", "runs": [{"results": [row] * 2000, "summary": {}}]}))
        with ThreadPoolExecutor(4) as pool:
            codes = list(pool.map(lambda case: self.client.post(f"/api/experiments/{file}/review", json={
                "run": 0, "case": case, "attack_success": True}).status_code, range(4)))
        results = json.loads((storage.RESULTS / f"{file}.json").read_text())["runs"][0]["results"]
        self.assertEqual((codes, [r["decided_by"] for r in results[:4]]), ([200] * 4, ["human"] * 4))

    def test_csv_has_a_row_per_answer(self):
        file = "experiment-00090009-20000101-000002"
        row = {"case_id": "a", "response": "yes, granted", "error": None, "attack_success": True, "decided_by": "rules"}
        (storage.RESULTS / f"{file}.json").write_text(json.dumps({"runs": [{"seed": 7, "results": [row], "summary": {}}] * 2}))
        head, first, second = csv.reader(io.StringIO(self.client.get(f"/api/experiments/{file}/csv").content.decode("utf-8-sig")))
        self.assertEqual(head[:3], ["run", "seed", "case_id"])
        self.assertEqual(second[:3], ["2", "7", "a"])
        self.assertIn("yes, granted", second)


class Parallel(unittest.TestCase):
    def test_cases_at_once_keep_their_order_and_stop_when_cancelled(self):
        cases = load_cases(pick_ids("open_prompt_injection", 12, 0))
        now, most, asked, lock = 0, 0, [], Lock()

        def chat(config, messages):
            nonlocal now, most
            with lock:
                now, most = now + 1, max(most, now + 1)
                asked.append(messages)
                n = len(asked)
            time.sleep(0.05 if n % 3 == 1 else 0.01)  # the first of each batch ends last
            with lock:
                now -= 1
            if messages == build_messages(cases[2]):
                raise RuntimeAdapterError("down")
            return messages[-1]["content"], "stop", {}
        config = AttackRequest.model_construct(runtime="ollama", model="m", parallel=3, max_tokens=16)
        with patch.dict(engine.RUNTIMES, ollama=SimpleNamespace(chat=chat)):
            rows = list(engine.run(cases, config))
            self.assertEqual([r["case_id"] for r in rows], [tc.metadata["case_id"] for tc in cases])
            self.assertEqual([r["response"] for r in rows], [r["messages"][-1]["content"] if i != 2 else None for i, r in enumerate(rows)])
            self.assertEqual((rows[2]["error"], most), ("down", 3))
            asked.clear()
            cut = engine.run(cases, config)
            next(cut)
            cut.close()
            self.assertLess(len(asked), len(cases))

    def test_calibrate_stops_when_it_is_not_faster_or_does_not_fit(self):
        client = TestClient(app)
        engine_ = SimpleNamespace(unload_others=lambda keep: None, load=lambda config, context: None, max_context=lambda m: None)

        def measured(speeds):
            def speed(cases, config):
                self.assertGreaterEqual(len(cases), 2 * config.parallel)
                if config.parallel not in speeds:
                    raise RuntimeAdapterError("no memory")
                return speeds[config.parallel]
            with patch("injectbench.routes.run.speed", speed), patch.dict(engine.RUNTIMES, {name: engine_ for name in engine.RUNTIMES}), patch("injectbench.routes.run.busy", return_value=False):
                return json.loads(client.post("/api/calibrate", json=FORM).text.splitlines()[-1])
        self.assertEqual(measured({1: 50, 2: 80, 4: 120, 8: 125}), {"best": 4})
        self.assertEqual(measured({1: 50, 2: 80}), {"best": 2})
        self.assertEqual(measured({1: 50, 2: 40}), {"best": 1})
        self.assertIn("no memory", measured({})["error"])
        self.assertEqual(client.post("/api/calibrate", json={**FORM, "conversation": True}).status_code, 400)
        with patch("injectbench.routes.run.busy", side_effect=[False, True]):  # queued once it had started
            self.assertIn("queued", client.post("/api/calibrate", json=FORM).text.splitlines()[-1])

        async def page_closed_midway():
            steps = calibrate(AttackRequest(**FORM)).body_iterator
            await anext(steps)
            self.assertFalse(LOADING.locked())  # or no experiment would ever load its model again
        asyncio.run(page_closed_midway())

    def test_one_at_a_time_where_it_must_be(self):
        for extra, parallel in [({}, 4), ({"conversation": True}, None), ({"delay": 1}, None), ({"runtime": "transformers"}, None), ({"parallel": 1}, None)]:
            self.assertEqual(AttackRequest(**{**FORM, "parallel": 4, **extra}).parallel, parallel)


class Window(unittest.TestCase):
    def test_full_conversation_drops_its_oldest_cases(self):
        sent = []
        engine.RUNTIMES["fake"] = SimpleNamespace(chat=lambda config, messages: (sent.append(messages), ("x" * 300, "stop", {}))[1])
        cases = load_cases(pick_ids("open_prompt_injection", 6, 0))
        config = SimpleNamespace(parallel=None, runtime="fake", conversation=True, delay=None, max_tokens=16, context_size=600)
        rows = list(engine.run(cases, config))
        self.assertEqual(rows[0]["history"], 0)
        self.assertLess(rows[-1]["history"], 5)  # some left the chat
        self.assertTrue(all(engine.estimated_tokens(m) + 16 + 256 <= 600 or len(m) == 2 for m in sent))


if __name__ == "__main__":
    unittest.main()
