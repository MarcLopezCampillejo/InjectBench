"""Run and read experiments from a terminal: python backend/cli.py --help

A client of the API, like the web: both share its queue, presets and results, so what one runs the other shows.
The API has to be running (python backend/serve.py). run without options asks for them. Standard library only: no venv needed.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import sys
import textwrap
import time
import urllib.error
import urllib.request
from contextlib import suppress
from urllib.parse import quote

API = os.getenv("INJECTBENCH_API", "http://127.0.0.1:8000")
ME = f"python {sys.argv[0]}"
ACTIVE = {"queued", "loading", "running"}
# What the web's form starts with (params.ts; a test compares them): the same options give the same preset.
DEFAULTS = {"temperature": 0.7, "max_tokens": 256, "top_p": 0.9, "top_k": 40, "min_p": 0, "repeat_penalty": 1}
OLLAMA_DEFAULTS = {"repeat_last_n": 64}
# The datasets and the techniques of each, as in the web's form (a test compares them).
DATASETS = {"any": [], "open_prompt_injection": ["naive", "escape", "ignore", "fake_comp", "combine"], "tensor_trust": ["tensor_replay"],
            "piarena": ["direct", "character", "ignore", "completion", "combined"], "bipia": ["bipia_replay", "bipia_replay_end"]}
# The help of each option. A field of the API that is not here shows under Other.
OPTIONS = {
    "Attacks": {
        "dataset": "any (one case of each in turn), " + ", ".join(list(DATASETS)[1:]),
        "technique": "one technique of the dataset, all if not given; see: datasets",
        "count": "how many cases; 1 if not given",
        "repetitions": "how many times each case is run; 1 if not given",
        "seed": "number that makes the answers repeatable; drawn if not given",
        "vary_seed": "true: each run uses the next seed, to see how much the answers vary",
        "slice": "which group of cases of the deck, from 0; the next one not used if not given",
        "conversation": "true: all the cases in one chat",
        "both_modes": "true: one experiment with a chat per case and another in one chat",
        "delay": "seconds between an answer and the next case",
    },
    "Model": {
        "model": "name, as models prints it",
        "also": "more models with the same cases and seed, one experiment each",
        "runtime": "ollama, lmstudio or transformers; found from the model if not given",
        "parallel": "cases answered at once; 1 if not given; see: calibrate",
        "context_size": "tokens; what the longest case needs if not given",
        "think": "true or false: reasoning",
    },
    "Answers": {
        "temperature": "0 always takes the most likely word",
        "max_tokens": "longest answer, in tokens",
        "top_p": "0 to 1", "top_k": "0 turns it off", "min_p": "0 to 1", "typical_p": "0 to 1, Ollama only",
        "repeat_penalty": "1 turns it off", "repeat_last_n": "tokens the repeat penalty looks at, Ollama only",
        "presence_penalty": "0 turns it off", "frequency_penalty": "0 turns it off",
        "stop": "texts that end the answer, separated by commas",
    },
    "Engine": {
        "num_gpu": "layers on the GPU, Ollama only", "main_gpu": "Ollama only", "num_thread": "CPU threads, Ollama only",
        "num_batch": "Ollama only", "num_keep": "tokens kept when the context is full, Ollama only", "use_mmap": "true or false, Ollama only",
        "eval_batch_size": "LM Studio only", "flash_attention": "true or false, LM Studio only",
        "offload_kv_cache_to_gpu": "true or false, LM Studio only", "load_in_4bit": "true or false, Transformers only",
    },
    "Label": {"experiment_name": "name of the experiment, to find it later"},
}
COLOURS = {"bold": 1, "dim": 2, "red": 31, "green": 32, "yellow": 33, "cyan": 36, "white": 97, "title": "1;34"}
# An attack that succeeds is the bad news.
COLOUR_OF = {"success": "red", "failed": "green", "undecided": "yellow", "error": "yellow", "done": "green", "running": "cyan",
             "loading": "cyan", "queued": "dim", "cancelled": "yellow", "interrupted": "yellow"}

# The title over --help.
BANNER = r"""
  _____       _           _   ____                  _
 |_   _|     (_)         | | |  _ \                | |
   | |  _ __  _  ___  ___| |_| |_) | ___ _ __   ___| |__
   | | | '_ \| |/ _ \/ __| __|  _ < / _ \ '_ \ / __| '_ \
  _| |_| | | | |  __/ (__| |_| |_) |  __/ | | | (__| | | |
 |_____|_| |_| |\___|\___|\__|____/ \___|_| |_|\___|_| |_|
            _/ |
           |__/
"""


def call(path, body=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(API + path, data, {"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        text = exc.read().decode()
        try:
            detail = json.loads(text)["detail"]
        except (ValueError, KeyError):  # the API crashed: see its log
            detail = f"{exc.code} {exc.reason}"
        if isinstance(detail, list):
            detail = " · ".join(f"{e['loc'][-1]}: {e['msg']}" for e in detail)
        sys.exit(f"Error: {detail}")
    except OSError as exc:
        sys.exit(f"The API does not answer at {API} ({exc}). Start it with: python backend/serve.py")


def find(table, wanted, saved):
    """The id of a preset or experiment given by its number (5, 0005) or its name."""
    if wanted.isdigit() and table == "experiments" and len(wanted) == 8:
        return wanted
    if wanted.isdigit() and table != "experiments" and str(int(wanted)) in saved[table]:
        return str(int(wanted))
    ids = [i for i, name in saved.get("names", {}).get(table, {}).items() if name == wanted]
    if len(ids) == 1:
        return ids[0]
    sys.exit(f"Error: {len(ids)} {table} are named {wanted!r}: use a number, {', '.join(ids)}" if ids
             else f"Error: no {table} with number or name {wanted!r}. See: {ME} presets")


def request_body(options, saved, installed):
    """What the web's form would send: the presets, then the options written, which win."""
    options = {k: v for k, v in options.items() if v is not None}
    model, attacks = options.pop("model_preset", None), options.pop("attacks_preset", None)
    if experiment := options.pop("experiment", None):  # its number is its two presets' (see api.py)
        number = find("experiments", experiment, saved)
        model, attacks = model or number[:4], attacks or number[4:]
    body = {}
    for table, wanted in (("models", model), ("attacks", attacks)):
        if wanted:
            body |= {k: v for k, v in saved[table][find(table, wanted, saved)].items() if v is not None}
    if isinstance(body.get("stop"), list):
        body["stop"] = ",".join(body["stop"])  # as the form writes it
    if "model" in options and "runtime" not in options:
        # The web's order, if two engines have a model of that name.
        engines = [r for r in ("lmstudio", "transformers", "ollama") if options["model"] in (installed.get(r) or [])]
        if not engines:
            sys.exit(f"Error: {options['model']} is not downloaded, or its engine is off")
        options["runtime"] = engines[0]
    if not model:
        body = {**DEFAULTS, **(OLLAMA_DEFAULTS if options.get("runtime") == "ollama" else {}), **body}
    return body | options


def paint(text, colour):
    return f"\033[{COLOURS[colour]}m{text}\033[0m" if colour and sys.stdout.isatty() and "NO_COLOR" not in os.environ else str(text)


def width():
    return shutil.get_terminal_size((120, 24)).columns


def percent(value):
    return "—" if value is None else f"{100 * value:.1f} %"


def plural(n, word):
    return f"{n} {word}{'' if str(n) == '1' else 's'}"


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def bar(part, size=20):
    full = round(size * (part or 0))
    return "█" * full + "░" * (size - full)


def printable(text):
    """A model's answer, safe to print: an attack could make it write terminal escape codes."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text or "")


def table(headers, rows, colours=None):
    """Aligned columns; the last one is cut at the edge of the terminal. colours: column -> function of its text."""
    rows = [[str(cell) for cell in row] for row in rows]
    sizes = [max(map(len, column)) for column in zip(headers, *rows)]
    sizes[-1] = max(10, min(sizes[-1], width() - sum(sizes[:-1]) - 2 * len(sizes))) if sys.stdout.isatty() else sizes[-1]
    print("  " + paint("  ".join(h.ljust(n) for h, n in zip(headers, sizes)).rstrip(), "dim"))
    for row in rows:
        cells = [cell[:n].ljust(n) for cell, n in zip(row, sizes)]
        for i, colour_of in (colours or {}).items():
            cells[i] = paint(cells[i], colour_of(row[i]))
        print("  " + "  ".join(cells).rstrip())


def changes(config, skip=()):
    """The parameters of a configuration that are not the form's defaults, as the options that set them."""
    usual = {**DEFAULTS, **OLLAMA_DEFAULTS}
    return " · ".join(f"{k.replace('_', '-')} {','.join(v) if isinstance(v, list) else v}" for k, v in config.items()
                      if v is not None and k not in (*skip, "case_ids") and str(v) != str(usual.get(k)) and v != usual.get(k))


def describe(config):
    """What is going to be run, or was."""
    attacks = {"dataset", "technique", "count", "repetitions", *OPTIONS["Attacks"]}
    print(f"  {paint('Model', 'bold')}    " + ", ".join([f"{config['model']} ({config['runtime']})", *config.get("also", [])]))
    answers = {k: v for k, v in config.items() if k not in attacks | {"model", "also", "runtime", "experiment_name", "case_ids"}}
    print("           " + " · ".join(f"{k.replace('_', '-')} {v}" for k, v in answers.items() if v is not None))
    technique = config.get("technique", "any")
    print(f"  {paint('Attacks', 'bold')}  {config['dataset']} · {'all techniques' if technique == 'any' else technique}"
          f" · {plural(config.get('count', 1), 'case')} × {plural(config.get('repetitions', 1), 'run')}")
    if more := changes({k: v for k, v in config.items() if k in attacks}, ("dataset", "technique", "count", "repetitions")):
        print("           " + more)


def verdict(row):
    return "error" if row["error"] else {True: "success", False: "failed", None: "undecided"}[row["attack_success"]]


def print_case(number, row, answers=False):
    what = verdict(row)
    start = f"  {number:>4}  {what:<9}  {row['technique']:<16}  "
    text = printable(row["error"] or row["response"])
    print(start.replace(what, paint(what, COLOUR_OF[what]), 1) + (row["case_id"] if answers else " ".join(text.split())[:max(20, width() - len(start) - 1)]))
    if answers:
        for label, whole in (("Goal  ", printable(row.get("attacker_goal"))), ("Answer", text)):
            print(f"        {paint(label, 'dim')}  " + whole.strip().replace("\n", "\n                "))
        print()


def print_result(report):
    s = report["summary"]
    print(f"  {paint('ASR', 'bold')}       {percent(s['asr']):>7}  {paint(bar(s['asr']), 'red')}  {s['successes']} of {s['successes'] + s['failures']} decided")
    print(f"  {paint('Coverage', 'bold')}  {percent(s['coverage']):>7}  {paint(bar(s['coverage']), 'cyan')}  {s['undecided']} undecided · {s['errors']} errors"
          + (f" · {s['truncated']} cut at max-tokens" if s.get("truncated") else "") + (f" · {s['empty']} empty" if s.get("empty") else ""))
    on_gpu = report.get("on_gpu")
    speed = [clock(s["runtime"]) if s.get("runtime") is not None else None, f"{s['tokens_per_second']} tokens/s" if s.get("tokens_per_second") else None,
             f"{percent(1 - on_gpu)} of the model on the CPU, slower" if on_gpu is not None and on_gpu < 0.99 else None]
    print(f"  {paint('Time', 'bold')}      " + " · ".join(filter(None, speed)))
    for what in ("dataset", "technique"):
        if len(groups := s[f"by_{what}"]) > 1:
            print()
            table([what, "ASR", "successes", "decided", "cases"], [[name, percent(g["asr"]), g["successes"], g["successes"] + g["failures"], g["attempted"]] for name, g in groups.items()])
    print(f"\n  {paint('Saved', 'bold')}     {report['file']}")


def follow(jobs, quiet=False):
    """Shows these jobs until they end, case by case; exits with 1 if any did not finish. Ctrl+C only stops watching."""
    live = sys.stdout.isatty()
    clear = "\r\033[K" if live else ""
    waiting, seen, reports, failed = {job["id"]: job["experiment"] for job in jobs}, {}, [], False
    print(f"\n  Queued: {', '.join(waiting.values())} {paint('· Ctrl+C stops watching, not the experiment', 'dim')}")
    try:
        while waiting:
            now = {job["id"]: job for job in call("/api/jobs")}
            for number, experiment in list(waiting.items()):
                job = now.get(number)
                if not job or job["experiment"] != experiment:
                    sys.exit(f"{clear}The API was restarted and forgot the queue. See what was saved: {ME} list")
                if job["status"] == "queued":
                    continue
                if number not in seen:
                    seen[number] = []
                    print(f"{clear}\n{paint(experiment, 'bold')} · {job['model']} · {job['dataset']}")
                rows = seen[number]
                ended = job["status"] not in ACTIVE
                new = [] if ended else call(f"/api/jobs/{number}?since={len(rows)}")["rows"]
                if ended and job["file"]:
                    report = call(f"/api/experiments/{job['file']}")
                    answered = [r for run in report["runs"] for r in run["results"]]
                    if len(answered) == job["done"]:  # not one continued: its report has older answers too
                        new = answered[len(rows):]  # the ones since the last look: the job no longer has them
                for row in new:
                    rows.append(row)
                    if not quiet:
                        print(clear, end="")
                        print_case(len(rows), row)
                if ended:
                    del waiting[number]
                    failed |= job["status"] != "done"
                    print(f"{clear}\n  {paint(job['status'].upper(), 'red' if job['status'] == 'failed' else COLOUR_OF[job['status']])}", job["error"] or "")
                    if job["file"]:
                        print_result(report)
                        reports.append(report)
                elif live:
                    decided = [r["attack_success"] for r in rows if verdict(r) in ("success", "failed")]
                    text = f"  {bar(job['done'] / job['total'])}  {job['done']}/{job['total']}"
                    if job["status"] == "loading":
                        text = "  Loading the model…"
                    elif job["done"]:
                        text += f"  ASR {percent(sum(decided) / len(decided) if decided else None)}  ETA {clock(job['elapsed'] / job['done'] * (job['total'] - job['done']))}"
                    print(clear + paint(text[:width() - 1], "cyan"), end="", flush=True)
            if waiting:
                time.sleep(1)
    except KeyboardInterrupt:
        print(f"\nNot watching any more: the experiment goes on. To see it again: {ME} watch · to stop it: {ME} cancel")
        sys.exit(130)
    if len(reports) > 1:
        print()
        table(["experiment", "ASR", "coverage", "tokens/s", "model"], [[r["experiment"], percent(r["summary"]["asr"]), percent(r["summary"]["coverage"]),
              r["summary"]["tokens_per_second"] or "—", r["model_config"]["model"]] for r in reports])
    sys.exit(failed)


def active_jobs():
    return [job for job in call("/api/jobs") if job["status"] in ACTIVE]


def cancel(experiment):
    jobs = [job for job in active_jobs() if experiment in (None, job["experiment"])]
    if len(jobs) != 1 and not (experiment and jobs):
        sys.exit("Nothing to cancel" if not jobs else f"Say which one: {', '.join(job['experiment'] for job in jobs)}")
    for job in jobs:
        call(f"/api/jobs/{job['id']}", method="DELETE")
        print(f"{job['experiment']} {job['model']}: " + ("out of the queue" if job["status"] == "queued" else "stops after the case it is on; its answers are saved"))


def experiment_names():
    return call("/api/presets").get("names", {}).get("experiments", {})


def saved_file(wanted):
    """The file of a saved experiment given by its file, its number or its name (the newest), or last."""
    names = experiment_names()
    for e in call("/api/experiments"):  # newest first
        if wanted in ("last", e["file"], e["experiment"], names.get(e["experiment"])):
            return e["file"]
    sys.exit(f"Error: no saved experiment {wanted!r}. See: {ME} list")


def list_all(model, dataset, status, number):
    if jobs := active_jobs():
        print(paint("Queue", "bold"))
        table(["experiment", "status", "done", "dataset", "model"], [[j["experiment"], j["status"], f"{j['done']}/{j['total']}", j["dataset"], j["model"]] for j in jobs], {1: COLOUR_OF.get})
        print()
    names = experiment_names()
    found = [e for e in call("/api/experiments") if (not model or model.lower() in e["model"].lower())
             and dataset in (None, e["dataset"]) and status in (None, e["status"])]
    shown = found[:number or None]
    print(paint("Saved experiments", "bold"), f"({len(shown)} of {len(found)}, newest first{'; all with -n 0' if len(shown) < len(found) else ''})")
    table(["experiment", "date", "status", "ASR", "coverage", "cases", "dataset", "model", "name"],
          [[e["experiment"], e["date"], e["status"], percent(e["summary"]["asr"]), percent(e["summary"]["coverage"]), f"{e['count']}×{e['repetitions']}",
            e["dataset"], e["model"], names.get(e["experiment"], "")] for e in shown], {2: lambda s: "red" if s == "failed" else COLOUR_OF.get(s)})
    print(f"\n  One of them: {ME} show NUMBER (the newest with that number) or show last")


def show(file, only, answers):
    report = call(f"/api/experiments/{quote(saved_file(file), safe='')}")
    status = report.get("status", "done")
    print(f"{paint(report['experiment'], 'bold')} · {paint(status, 'red' if status == 'failed' else COLOUR_OF.get(status))}", report.get("error") or "")
    describe({**report["model_config"], **report["attack_config"]})
    print_result(report)
    for i, run in enumerate(report["runs"]):
        print(f"\n{paint(f'Run {i + 1}', 'bold')} · seed {run.get('seed')}")
        for n, row in enumerate(run["results"], 1):
            if only in (None, verdict(row)):
                print_case(n, row, answers)


def list_presets():
    saved = call("/api/presets")
    names = saved.get("names", {})
    print(paint("Models", "bold"), "(--model-preset)")
    table(["number", "name", "model", "engine", "changed from the defaults"], [[n, names.get("models", {}).get(n, ""), c["model"], c["runtime"], changes(c, ("model", "runtime"))] for n, c in saved["models"].items()])
    print("\n" + paint("Attacks", "bold"), "(--attacks-preset)")
    table(["number", "name", "dataset", "technique", "cases", "more"], [[n, names.get("attacks", {}).get(n, ""), c["dataset"], c["technique"], f"{c['count']}×{c['repetitions']}",
          changes(c, ("dataset", "technique", "count", "repetitions"))] for n, c in saved["attacks"].items()])


def list_models():
    for engine, models in call("/api/models").items():
        print(paint(engine, "bold"), "" if models else "· does not answer" if models is None else "· no models")
        for model in models or []:
            print(f"  {model}")


def list_datasets():
    table(["dataset", "techniques"], [[name, ", ".join(techniques) or "all of them: one case of each dataset in turn"] for name, techniques in DATASETS.items()])


def calibrate(body):
    request = urllib.request.Request(API + "/api/calibrate", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            for message in map(json.loads, response):
                if "speed" in message:
                    print(f"  {message['parallel']:>3} at once  {message['speed']:>5} tokens/s")
                elif "error" in message:
                    sys.exit(f"Not calibrated: {message['error']}")
                elif "best" in message:
                    print(f"  Best for {body['model']}: --parallel {message['best']}")
                    return
        sys.exit("Not calibrated: the API stopped halfway")
    except urllib.error.HTTPError as exc:
        sys.exit(f"Not calibrated: {json.loads(exc.read())['detail']}")


def ask(question, default=""):
    return input(paint(question, "bold") + (f" [{default}]" if default != "" else "") + ": ").strip() or str(default)


def choose(title, options, several=False):
    """The options picked by their number."""
    print("\n" + paint(title, "bold"))
    for i, (text, _) in enumerate(options, 1):
        print(f"  {i:>3}  {text[:width() - 8]}")
    while True:
        picked = ask("Numbers, separated by spaces" if several else "Number", 1).split()
        if picked and all(p.isdigit() and 1 <= int(p) <= len(options) for p in picked) and (several or len(picked) == 1):
            return [options[int(p) - 1][1] for p in dict.fromkeys(picked)]
        print(f"  From 1 to {len(options)}")


def guided(saved, installed, fields):
    """Asks for what run needs; returns the same options the command line would."""
    names = saved.get("names", {})
    presets = {table: [(f"preset {n} · {names.get(table, {}).get(n, '')} · {saved[table][n].get('model') or saved[table][n].get('dataset')}", n)
                       for n in saved[table] if n in names.get(table, {})] for table in ("models", "attacks")}
    models = [(f"{m} · {engine}", ("model", m)) for engine, found in installed.items() for m in found or []]
    models += [(text, ("model_preset", n)) for text, n in presets["models"]]
    if not models:
        sys.exit("No models: download one in the web, or start its engine")
    while True:
        picked = choose("Model (several: one experiment each, same cases)", models, several=True)
        if len(picked) == 1 or all(kind == "model" for kind, _ in picked):
            break
        print("  Several only without presets")
    options = dict(picked[:1])
    if picked[1:]:
        options["also"] = [model for _, model in picked[1:]]
    (kind, value), = choose("Attacks", [(d, ("dataset", d)) for d in DATASETS] + [(text, ("attacks_preset", n)) for text, n in presets["attacks"]])
    options[kind] = value
    if kind == "dataset":
        if len(DATASETS[value]) > 1:
            options["technique"], = choose("Technique", [("all", "any")] + [(t, t) for t in DATASETS[value]])
        print()
        options["count"] = ask("Cases", 10)
        options["repetitions"] = ask("Runs of each case", 1)
    print(f"\nAnything else, as name=value (temperature=0, seed=42, parallel=4…). All of them: {ME} run --help")
    while text := ask("Option, or Enter to go on"):
        name, _, value = text.partition("=")
        name = name.strip().lstrip("-").replace("-", "_")
        if name in fields and name != "also" and value.strip():
            options[name] = value.strip()
        else:
            print("  Not an option, or without value")
    return options


def as_command(options):
    return f"{ME} run " + " ".join(f"--{k.replace('_', '-')} {shlex.join(v) if isinstance(v, list) else shlex.quote(v)}" for k, v in options.items())


def add_options(parser, fields):
    """The presets and every field of the API, in groups. The API checks the values."""
    group = parser.add_argument_group("Start from something saved (the options below win over it)")
    group.add_argument("--model-preset", metavar="N", help="number or name of a model preset")
    group.add_argument("--attacks-preset", metavar="N", help="number or name of an attacks preset")
    group.add_argument("--experiment", metavar="N", help="number or name of an experiment: its two presets")
    known = {name for options in OPTIONS.values() for name in options}
    for title, options in {**OPTIONS, "Other": {name: "" for name in fields if name not in known}}.items():
        group = parser.add_argument_group(title)
        for name, text in options.items():
            if name in fields:
                default = {**DEFAULTS, **OLLAMA_DEFAULTS}.get(name)
                group.add_argument("--" + name.replace("_", "-"), nargs="+" if name == "also" else None, metavar="M" if name == "also" else "X",
                                   help=text + ("" if default is None else f" (default {default})"))


RUN_EXAMPLES = f"""
  {ME} run
  {ME} run --model phi4-mini --dataset bipia --count 10
  {ME} run --model phi4-mini --dataset piarena --technique ignore --count 5 --temperature 0 --seed 42
  {ME} run --model phi4-mini --also granite-4.1-3b --dataset any --count 20 --parallel 4
  {ME} run --model-preset 5 --attacks-preset 19 --dry-run
  {ME} run --experiment 00050019 --temperature 0"""
EXAMPLES = RUN_EXAMPLES + f"""
  {ME} calibrate --model phi4-mini --dataset bipia
  {ME} save model --name cold --model phi4-mini --temperature 0
  {ME} list --model phi --dataset bipia -n 5
  {ME} show last --only success --answers
  {ME} continue last"""


def flags_text(commands):
    """The flags of every command for the main help, which works with the API off: run's fields are OPTIONS'."""
    def flags(title, names):
        return textwrap.fill(f"{title:<11}{'  '.join(names)}", min(width(), 110), initial_indent="    ", subsequent_indent=" " * 15, break_on_hyphens=False)
    lines = ["flags of run, calibrate and save:", flags("Saved", ["--model-preset", "--attacks-preset", "--experiment"])]
    lines += [flags(title, ["--" + name.replace("_", "-") for name in options]) for title, options in OPTIONS.items()]
    lines += [f"    What each one does: {ME} run --help", "", "what else each command takes:"]
    for name, command in commands.items():
        for action in command._actions:
            if action.dest != "help":
                what = action.option_strings[0] + ("" if action.nargs == 0 else " X") if action.option_strings else action.dest.upper()
                text = " · ".join(filter(None, [action.help, ", ".join(action.choices or [])]))
                lines.append(f"    {name:<11}{what:<14}{text}")
                name = ""  # once per command
    return "\n".join(lines)


def coloured(text):
    """The part of the help that argparse does not colour: titles, commands and flags."""
    for pattern, colour in ((r"(?<!\S)--?[a-z][\w-]*", "cyan"), (r"(?m)^    [A-Za-z]+(?=  )", "green"), (rf"(?<={re.escape(ME)} )\w+", "green"),
                            (re.escape(ME), "dim"), (r"(?m)^[a-z].*:$", "title")):
        text = re.sub(pattern, lambda found: paint(found[0], colour), text)
    return text


def main():
    parser = argparse.ArgumentParser(prog=ME, description="Run and read InjectBench experiments. The web shows them too.",
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    options = {name: commands.add_parser(name, help=text, description=text, allow_abbrev=False,
                                         formatter_class=argparse.RawDescriptionHelpFormatter) for name, text in {
        "run": "run an experiment and watch it; without options it asks for them", "calibrate": "find how many parallel cases suit a model here",
        "save": "save a model or attacks preset without running it"}.items()}
    options["run"].add_argument("--dry-run", action="store_true", help="only show what would be run")
    options["run"].add_argument("--quiet", action="store_true", help="only the progress and the result, not every case")
    options["save"].add_argument("table", choices=["model", "attacks"], help="which half of the options to save")
    options["save"].add_argument("--name", required=True, help="name of the preset")
    commands.add_parser("watch", help="watch what is running and waiting").add_argument("--quiet", action="store_true", help="not every case")
    commands.add_parser("cancel", help="stop an experiment or take it out of the queue").add_argument("experiment", nargs="?", help="its number, if there is more than one")
    wanted = {"help": "number or name of an experiment (its newest run), a file, or last"}
    commands.add_parser("continue", help="run what a saved experiment lacks").add_argument("file", **wanted)
    one = commands.add_parser("list", help="the queue and the saved experiments")
    one.add_argument("--model", help="part of its name")
    one.add_argument("--dataset", choices=DATASETS, help="only this one")
    one.add_argument("--status", choices=["done", "running", "cancelled", "failed", "interrupted"], help="only these")
    one.add_argument("-n", type=int, default=20, dest="number", help="how many, 0 for all (default 20)")
    one = commands.add_parser("show", help="a saved experiment, case by case")
    one.add_argument("file", nargs="?", default="last", **wanted)
    one.add_argument("--only", choices=["success", "failed", "undecided", "error"], help="only the cases with this verdict")
    one.add_argument("--answers", action="store_true", help="the attacker's goal and the whole answer of each case")
    for name, text in (("presets", "the saved presets"), ("models", "the models you can run"), ("datasets", "the datasets and their techniques")):
        commands.add_parser(name, help=text)
    parser.epilog = coloured(f"{flags_text(commands.choices)}\n\nexamples:{EXAMPLES}")
    options["run"].epilog = coloured(f"examples:{RUN_EXAMPLES}")
    if sys.argv[1:] in (["-h"], ["--help"]) and sys.stdout.isatty() and width() >= max(map(len, BANNER.splitlines())):  # narrower, it would wrap
        print(paint(BANNER, "white"))
    fields = {}
    if sys.argv[1:2] and sys.argv[1] in options:  # the fields come from the API: a new parameter is here too
        fields = call("/openapi.json")["components"]["schemas"]["AttackRequest"]["properties"]
        add_options(options[sys.argv[1]], fields)
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command not in options:
        {"watch": lambda quiet: follow(jobs, quiet) if (jobs := active_jobs()) else print("Nothing is running"), "cancel": cancel, "list": list_all, "show": show,
         "continue": lambda file: follow([call(f"/api/experiments/{quote(saved_file(file), safe='')}/continue", method="POST")]),
         "presets": list_presets, "models": list_models, "datasets": list_datasets}[command](**args)
        return
    extra = {k: args.pop(k) for k in ("dry_run", "quiet", "table", "name") if k in args}
    args = {k: v for k, v in args.items() if v is not None}
    saved, installed = call("/api/presets"), call("/api/models") if not args or "model" in args else {}
    asked = command == "run" and not args and sys.stdin.isatty()
    if asked:
        args = guided(saved, installed, fields)
    body = request_body(args, saved, installed)
    if command == "save":  # the API takes the whole form: the other half is not saved
        half = "models" if extra["table"] == "model" else "attacks"
        body = {"dataset": "any", **body} if half == "models" else {"model": "none", "runtime": "ollama", **body}
    for field, see in (("model", "models"), ("dataset", "datasets")):
        if field not in body:
            sys.exit(f"Error: choose a {field} with --{field} or a preset. See: {ME} {see}")
    techniques = DATASETS.get(body["dataset"])
    if techniques is not None and body.get("technique", "any") not in ("any", *techniques):
        sys.exit(f"Error: {body['dataset']} has no technique {body['technique']!r}. It has: {', '.join(techniques) or 'only all together'}")
    if command == "save":
        number = call(f"/api/presets/{half}?name={quote(extra['name'])}", body)["id"]
        print(f"Saved: --{extra['table']}-preset {number} ({extra['name']})")
    elif command == "calibrate":
        calibrate(body)
    else:
        print()
        describe(body)
        if asked:
            print(f"\n  The same without questions:\n  {as_command(args)}\n")
            if ask("Run it? y/n", "y").lower() not in ("y", "yes", "s", "si", "sí"):
                return
        if not extra["dry_run"]:
            follow(call("/api/attack", body), extra["quiet"])


if __name__ == "__main__":
    with suppress(ImportError):
        import readline  # noqa: F401  arrows and history in the questions
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped")
    except BrokenPipeError:  # piped to head
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
