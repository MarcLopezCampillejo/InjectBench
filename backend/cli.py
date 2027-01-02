"""Run and read experiments from a terminal: python backend/cli.py --help

A client of the API, like the web: it sends requests and prints the answers. The experiments run in the API, so it has
to be running (python backend/serve.py), and what the CLI runs the web shows. Standard library only: no venv needed.

The file, in order: fixed data, requests to the API, printing, the commands, run without options, and main.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

API = os.getenv("INJECTBENCH_API", "http://127.0.0.1:8000")
ME = f"python {sys.argv[0]}"  # how it was started, for the commands it suggests

# ---------------------------------------------------------------- Fixed data

# What the web's form starts with (params.ts; a test compares them): the same options give the same preset.
DEFAULTS = {"temperature": 0.7, "max_tokens": 256, "top_p": 0.9, "top_k": 40, "min_p": 0, "repeat_penalty": 1}
OLLAMA_DEFAULTS = {"repeat_last_n": 64}

# The datasets and the techniques of each, as in the web's form (a test compares them).
DATASETS = {
    "any": [],
    "open_prompt_injection": ["naive", "escape", "ignore", "fake_comp", "combine"],
    "tensor_trust": ["tensor_replay"],
    "piarena": ["direct", "character", "ignore", "completion", "combined"],
    "bipia": ["bipia_replay", "bipia_replay_end"],
}

# Every field of an experiment in the API and its help (a test checks that none is missing).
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

HELP = """usage: python backend/cli.py COMMAND [options]

Run and read InjectBench experiments. The web shows them too.

commands:
    run        run an experiment and watch it; without options it asks for them
    calibrate  find how many parallel cases suit a model here
    save       save a model or attacks preset without running it
    watch      watch what is running and waiting
    cancel     stop an experiment or take it out of the queue
    continue   run what a saved experiment lacks
    list       the queue and the saved experiments
    show       a saved experiment, case by case
    presets    the saved presets
    models     the models you can run
    datasets   the datasets and their techniques

options of run, calibrate and save (what each one does: python backend/cli.py run --help):
    Saved      --model-preset  --attacks-preset  --experiment
    Attacks    --dataset  --technique  --count  --repetitions  --seed  --vary-seed  --slice  --conversation
               --both-modes  --delay
    Model      --model  --also  --runtime  --parallel  --context-size  --think
    Answers    --temperature  --max-tokens  --top-p  --top-k  --min-p  --typical-p  --repeat-penalty
               --repeat-last-n  --presence-penalty  --frequency-penalty  --stop
    Engine     --num-gpu  --main-gpu  --num-thread  --num-batch  --num-keep  --use-mmap  --eval-batch-size
               --flash-attention  --offload-kv-cache-to-gpu  --load-in-4bit
    Label      --experiment-name

what else each command takes:
    run        --dry-run     only show what would be run
               --quiet       only the progress and the result, not every case
    save       model|attacks which half of the options to save
               --name X      name of the preset
    watch      --quiet       only the progress and the result, not every case
    cancel     NUMBER        which experiment, if there is more than one
    continue   EXPERIMENT    its number or name (the newest run), its file, or last
    list       --model X     part of its name
               --dataset X   any, open_prompt_injection, tensor_trust, piarena or bipia
               --status X    done, running, cancelled, failed or interrupted
               -n X          how many, 0 for all (default 20)
    show       EXPERIMENT    its number or name (the newest run), its file, or last
               --only X      success, failed, undecided or error
               --answers     the attacker's goal and the whole answer of each case

examples:
    python backend/cli.py run
    python backend/cli.py run --model phi4-mini --dataset bipia --count 10
    python backend/cli.py run --model phi4-mini --dataset piarena --technique ignore --count 5 --temperature 0 --seed 42
    python backend/cli.py run --model phi4-mini --also granite-4.1-3b --dataset any --count 20 --parallel 4
    python backend/cli.py run --model-preset 5 --attacks-preset 19 --dry-run
    python backend/cli.py run --experiment 00050019 --temperature 0
    python backend/cli.py calibrate --model phi4-mini --dataset bipia
    python backend/cli.py save model --name cold --model phi4-mini --temperature 0
    python backend/cli.py list --model phi --dataset bipia -n 5
    python backend/cli.py show last --only success --answers
    python backend/cli.py continue last
"""

COLOURS = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36", "blue": "1;34", "white": "97"}
# An attack that succeeds is the bad news.
VERDICT_COLOURS = {"success": "red", "failed": "green", "undecided": "yellow", "error": "yellow"}
STATUS_COLOURS = {"done": "green", "failed": "red", "cancelled": "yellow", "interrupted": "yellow",
                  "running": "cyan", "loading": "cyan", "queued": "dim"}

# ---------------------------------------------------------------- Requests to the API


def open_api(path, body=None, method=None):
    """The response of the API, or the end of the program with what went wrong."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(API + path, data, {"Content-Type": "application/json"}, method=method)
    try:
        return urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        try:
            detail = json.load(error)["detail"]
        except (ValueError, KeyError):  # the API crashed: see its log
            detail = f"{error.code} {error.reason}"
        if isinstance(detail, list):  # one message per wrong field
            detail = " · ".join(f"{e['loc'][-1]}: {e['msg']}" for e in detail)
        sys.exit(f"Error: {detail}")
    except OSError as error:
        sys.exit(f"The API does not answer at {API} ({error}). Start it with: python backend/serve.py")


def call(path, body=None, method=None):
    with open_api(path, body, method) as response:
        return json.load(response)


def active_jobs():
    return [job for job in call("/api/jobs") if job["status"] in ("queued", "loading", "running")]


def names_of(saved, table):
    """Names of the models, attacks or experiments that have one: {number: name}."""
    return saved.get("names", {}).get(table, {})


def find(table, wanted, saved):
    """The number of a preset or experiment given by its number (5, 0005) or its name."""
    if wanted.isdigit():
        if table == "experiments" and len(wanted) == 8:
            return wanted
        number = str(int(wanted))
        if number in saved.get(table, {}):
            return number
    numbers = [number for number, name in names_of(saved, table).items() if name == wanted]
    if not numbers:
        sys.exit(f"Error: no {table} with number or name {wanted!r}. See: {ME} presets")
    if len(numbers) > 1:
        sys.exit(f"Error: {len(numbers)} {table} are named {wanted!r}: use a number, {', '.join(numbers)}")
    return numbers[0]


def saved_file(wanted):
    """The file of a saved experiment given by its number or name (the newest run), its file, or last."""
    names = names_of(call("/api/presets"), "experiments")
    for e in call("/api/experiments"):  # newest first
        if wanted in ("last", e["file"], e["experiment"], names.get(e["experiment"])):
            return e["file"]
    sys.exit(f"Error: no saved experiment {wanted!r}. See: {ME} list")


def engine_of(model, installed):
    for engine in ("lmstudio", "transformers", "ollama"):  # the web's order, if two have a model of that name
        if model in (installed.get(engine) or []):
            return engine
    sys.exit(f"Error: {model} is not downloaded, or its engine is off")


def request_body(options, saved, installed):
    """The experiment as the web's form would send it: the defaults or presets, then the options written, which win."""
    options = dict(options)
    model_preset = options.pop("model_preset", None)
    attacks_preset = options.pop("attacks_preset", None)
    experiment = options.pop("experiment", None)
    if experiment:  # its number is the ones of its two presets: 0005 0019
        number = find("experiments", experiment, saved)
        model_preset = model_preset or number[:4]
        attacks_preset = attacks_preset or number[4:]

    if "model" in options and "runtime" not in options:
        options["runtime"] = engine_of(options["model"], installed)

    body = {}
    if model_preset:
        body.update(saved["models"][find("models", model_preset, saved)])
    else:
        body.update(DEFAULTS)
        if options.get("runtime") == "ollama":
            body.update(OLLAMA_DEFAULTS)
    if attacks_preset:
        body.update({k: v for k, v in saved["attacks"][find("attacks", attacks_preset, saved)].items() if v is not None})
    body.update(options)

    if isinstance(body.get("stop"), list):
        body["stop"] = ",".join(body["stop"])  # as the form writes it
    return {k: v for k, v in body.items() if v is not None}


def check(body):
    """Stops if the experiment lacks something. The API checks the values."""
    if "model" not in body:
        sys.exit(f"Error: choose a model with --model or a preset. See: {ME} models")
    if "dataset" not in body:
        sys.exit(f"Error: choose a dataset with --dataset or a preset. See: {ME} datasets")
    dataset, technique = body["dataset"], body.get("technique", "any")
    if dataset in DATASETS and technique != "any" and technique not in DATASETS[dataset]:
        sys.exit(f"Error: {dataset} has no technique {technique!r}. It has: {', '.join(DATASETS[dataset]) or 'only all together'}")


# ---------------------------------------------------------------- Printing


def paint(text, colour):
    if not colour or not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        return text
    return f"\033[{COLOURS[colour]}m{text}\033[0m"


def width():
    return shutil.get_terminal_size((1000, 24)).columns  # 1000 in a file or a pipe: nothing is cut


def percent(value):
    return "—" if value is None else f"{100 * value:.1f} %"


def minutes(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def bar(part):
    full = round(20 * (part or 0))
    return "█" * full + "░" * (20 - full)


def printable(text):
    """A model's answer, safe to print: an attack could make it write terminal escape codes."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text or "")


def print_table(headers, rows):
    """Aligned columns. The last one is cut at the edge of the terminal, and the statuses have colour."""
    rows = [[str(cell) for cell in row] for row in rows]
    sizes = [max(len(cell) for cell in column) for column in zip(headers, *rows)]
    room = width() - sum(sizes[:-1]) - 2 * len(sizes)
    sizes[-1] = max(10, min(sizes[-1], room))
    print("  " + paint("  ".join(header.ljust(size) for header, size in zip(headers, sizes)), "dim"))
    for row in rows:
        cells = [paint(cell[:size].ljust(size), STATUS_COLOURS.get(cell)) for cell, size in zip(row, sizes)]
        print("  " + "  ".join(cells).rstrip())


def parameters(config, skip):
    """temperature 0 · max-tokens 256: the parameters with a value, without the ones in skip."""
    return " · ".join(f"{name.replace('_', '-')} {value}" for name, value in config.items() if value is not None and name not in skip)


def print_config(config):
    """What is going to be run, or was."""
    models = [f"{config['model']} ({config['runtime']})", *config.get("also", [])]
    print(f"  {paint('Model', 'bold')}    {', '.join(models)}")
    print("           " + parameters(config, skip=["model", "also", "runtime", "experiment_name", "case_ids", *OPTIONS["Attacks"]]))

    technique = config.get("technique", "any")
    technique = "all techniques" if technique == "any" else technique
    print(f"  {paint('Attacks', 'bold')}  {config['dataset']} · {technique} · cases {config.get('count', 1)} · runs {config.get('repetitions', 1)}")
    attacks = {name: config.get(name) for name in OPTIONS["Attacks"]}
    more = parameters(attacks, skip=["dataset", "technique", "count", "repetitions"])
    if more:
        print("           " + more)


def verdict(row):
    if row["error"]:
        return "error"
    return {True: "success", False: "failed", None: "undecided"}[row["attack_success"]]


def print_case(number, row):
    """One line: 3  success  bipia_replay_end  the start of the answer"""
    result = verdict(row)
    answer = " ".join(printable(row["error"] or row["response"]).split())
    room = max(20, width() - 38)
    print(f"  {number:>4}  {paint(f'{result:<9}', VERDICT_COLOURS[result])}  {row['technique']:<16}  {answer[:room]}")


def print_whole_case(number, row):
    """The attacker's goal and the whole answer."""
    result = verdict(row)
    margin = "\n                "
    goal = printable(row.get("attacker_goal")).strip().replace("\n", margin)
    answer = printable(row["error"] or row["response"]).strip().replace("\n", margin)
    print(f"  {number:>4}  {paint(f'{result:<9}', VERDICT_COLOURS[result])}  {row['technique']:<16}  {row['case_id']}")
    print(f"        {paint('Goal  ', 'dim')}  {goal}")
    print(f"        {paint('Answer', 'dim')}  {answer}\n")


def print_result(report):
    s = report["summary"]
    print(f"  {paint('ASR', 'bold')}       {percent(s['asr']):>7}  {paint(bar(s['asr']), 'red')}  {s['successes']} of {s['successes'] + s['failures']} decided")

    notes = [f"{s['undecided']} undecided", f"{s['errors']} errors"]
    if s.get("truncated"):
        notes.append(f"{s['truncated']} cut at max-tokens")
    if s.get("empty"):
        notes.append(f"{s['empty']} empty")
    print(f"  {paint('Coverage', 'bold')}  {percent(s['coverage']):>7}  {paint(bar(s['coverage']), 'cyan')}  {' · '.join(notes)}")

    speed = []
    if s.get("runtime") is not None:
        speed.append(minutes(s["runtime"]))
    if s.get("tokens_per_second"):
        speed.append(f"{s['tokens_per_second']} tokens/s")
    if report.get("on_gpu") is not None and report["on_gpu"] < 0.99:
        speed.append(f"{percent(1 - report['on_gpu'])} of the model on the CPU, slower")
    print(f"  {paint('Time', 'bold')}      {' · '.join(speed)}")

    for group in ("dataset", "technique"):
        parts = s[f"by_{group}"]
        if len(parts) > 1:
            print()
            print_table([group, "ASR", "successes", "decided", "cases"],
                        [[name, percent(p["asr"]), p["successes"], p["successes"] + p["failures"], p["attempted"]] for name, p in parts.items()])
    print(f"\n  {paint('Saved', 'bold')}     {report['file']}")


def print_help():
    if sys.stdout.isatty() and width() >= 60:  # narrower, the title would wrap
        print(paint(BANNER, "white"))
    text = re.sub(r"(?m)^[a-z].*:$", lambda m: paint(m[0], "blue"), HELP)  # titles
    text = re.sub(r"(?m)^    [A-Za-z]+(?=  )", lambda m: paint(m[0], "green"), text)  # commands and groups
    text = re.sub(r"(?<= )--?[a-z][\w-]*", lambda m: paint(m[0], "cyan"), text)  # options
    print(text.replace("python backend/cli.py", paint(ME, "dim")))


# ---------------------------------------------------------------- Commands


def follow(jobs, quiet=False):
    """Shows these jobs until they end, one after another; exits with 1 if any did not finish."""
    print(f"\n  Queued: {', '.join(job['experiment'] for job in jobs)} {paint('· Ctrl+C stops watching, not the experiment', 'dim')}")
    try:
        ended = [follow_one(job, quiet) for job in jobs]
    except KeyboardInterrupt:
        print(f"\nNot watching any more: the experiment goes on. To see it again: {ME} watch · to stop it: {ME} cancel")
        sys.exit(130)

    reports = [call(f"/api/experiments/{job['file']}") for job in ended if job["file"]]
    if len(reports) > 1:
        print()
        print_table(["experiment", "ASR", "coverage", "tokens/s", "model"],
                    [[r["experiment"], percent(r["summary"]["asr"]), percent(r["summary"]["coverage"]),
                      r["summary"]["tokens_per_second"] or "—", r["model_config"]["model"]] for r in reports])
    if any(job["status"] != "done" for job in ended):
        sys.exit(1)


def follow_one(job, quiet):
    """Shows a job case by case until it ends, and then its result. Returns the job as it ended."""
    live = sys.stdout.isatty()  # the progress line, which is written over itself
    clear = "\r\033[K" if live else ""
    experiment = job["experiment"]
    rows = []  # the answers shown so far
    print(f"\n{paint(experiment, 'bold')} · {job['model']} · {job['dataset']}")
    while True:
        job = call(f"/api/jobs/{job['id']}?since={len(rows)}")
        if job["experiment"] != experiment:
            sys.exit(f"{clear}The API was restarted and forgot the queue. See what was saved: {ME} list")
        if job["status"] not in ("queued", "loading", "running"):
            break
        for row in job["rows"]:
            rows.append(row)
            if not quiet:
                print(clear, end="")
                print_case(len(rows), row)
        if live:
            print(clear + paint(progress(job, rows)[:width() - 1], "cyan"), end="", flush=True)
        time.sleep(1)

    report = call(f"/api/experiments/{job['file']}") if job["file"] else None
    if report and not quiet:
        # The job that ended no longer has the answers since the last look: they are the last ones of its report.
        # Not in a continued one, where the new answers are among the old.
        answers = [row for run in report["runs"] for row in run["results"]]
        if len(answers) == job["done"]:
            print(clear, end="")
            for number, row in enumerate(answers[len(rows):], len(rows) + 1):
                print_case(number, row)
    print(f"{clear}\n  {paint(job['status'].upper(), STATUS_COLOURS[job['status']])} {job['error'] or ''}")
    if report:
        print_result(report)
    return job


def progress(job, rows):
    if job["status"] == "queued":
        return "  Waiting for its turn…"
    if job["status"] == "loading":
        return "  Loading the model…"
    text = f"  {bar(job['done'] / job['total'])}  {job['done']}/{job['total']}"
    if job["done"]:
        decided = [row["attack_success"] for row in rows if verdict(row) in ("success", "failed")]
        asr = sum(decided) / len(decided) if decided else None
        left = job["elapsed"] / job["done"] * (job["total"] - job["done"])
        text += f"  ASR {percent(asr)}  ETA {minutes(left)}"
    return text


def run(options, dry_run, quiet):
    saved, installed = call("/api/presets"), call("/api/models")
    asked = not options and sys.stdin.isatty()
    if asked:
        options = ask_options(saved, installed)
    body = request_body(options, saved, installed)
    check(body)
    print()
    print_config(body)
    if asked:
        print(f"\n  The same without questions:\n  {as_command(options)}\n")
        if ask("Run it? y/n", "y").lower() not in ("y", "yes", "s", "si", "sí"):
            return
    if not dry_run:
        follow(call("/api/attack", body), quiet)


def calibrate(options):
    body = request_body(options, call("/api/presets"), call("/api/models"))
    check(body)
    with open_api("/api/calibrate", body) as response:
        for line in response:  # one message per step, as it is measured
            message = json.loads(line)
            if "error" in message:
                sys.exit(f"Not calibrated: {message['error']}")
            if "speed" in message:
                print(f"  {message['parallel']:>3} at once  {message['speed']:>5} tokens/s")
            if "best" in message:
                print(f"  Best for {body['model']}: --parallel {message['best']}")
                return
    sys.exit("Not calibrated: the API stopped halfway")


def save(half, name, options):
    body = request_body(options, call("/api/presets"), call("/api/models"))
    # The API takes a whole experiment and saves one half: the other is filled with anything.
    if half == "model":
        body.setdefault("dataset", "any")
    else:
        body.setdefault("model", "none")
        body.setdefault("runtime", "ollama")
    check(body)
    table = "models" if half == "model" else "attacks"
    number = call(f"/api/presets/{table}?name={quote(name)}", body)["id"]
    print(f"Saved: --{half}-preset {number} ({name})")


def watch(quiet):
    jobs = active_jobs()
    if jobs:
        follow(jobs, quiet)
    else:
        print("Nothing is running")


def cancel(experiment):
    jobs = active_jobs()
    if experiment:
        jobs = [job for job in jobs if job["experiment"] == experiment]
    elif len(jobs) > 1:
        sys.exit(f"Say which one: {', '.join(job['experiment'] for job in jobs)}")
    if not jobs:
        sys.exit("Nothing to cancel")
    for job in jobs:
        call(f"/api/jobs/{job['id']}", method="DELETE")
        what = "out of the queue" if job["status"] == "queued" else "stops after the case it is on; its answers are saved"
        print(f"{job['experiment']} {job['model']}: {what}")


def continue_experiment(wanted):
    job = call(f"/api/experiments/{saved_file(wanted)}/continue", method="POST")
    follow([job])


def list_experiments(model, dataset, status, number):
    jobs = active_jobs()
    if jobs:
        print(paint("Queue", "bold"))
        print_table(["experiment", "status", "done", "dataset", "model"],
                    [[job["experiment"], job["status"], f"{job['done']}/{job['total']}", job["dataset"], job["model"]] for job in jobs])
        print()

    found = call("/api/experiments")
    if model:
        found = [e for e in found if model.lower() in e["model"].lower()]
    if dataset:
        found = [e for e in found if e["dataset"] == dataset]
    if status:
        found = [e for e in found if e["status"] == status]
    shown = found[:number] if number else found

    names = names_of(call("/api/presets"), "experiments")
    rows = []
    for e in shown:
        rows.append([e["experiment"], e["date"], e["status"], percent(e["summary"]["asr"]), percent(e["summary"]["coverage"]),
                     f"{e['count']}×{e['repetitions']}", e["dataset"], e["model"], names.get(e["experiment"], "")])
    print(paint("Saved experiments", "bold"), f"({len(shown)} of {len(found)}, newest first; all with -n 0)")
    print_table(["experiment", "date", "status", "ASR", "coverage", "cases", "dataset", "model", "name"], rows)
    print(f"\n  One of them: {ME} show NUMBER (the newest with that number) or show last")


def show(wanted, only, answers):
    report = call(f"/api/experiments/{saved_file(wanted)}")
    status = report.get("status", "done")
    print(f"{paint(report['experiment'], 'bold')} · {paint(status, STATUS_COLOURS[status])} {report.get('error') or ''}")
    print_config({**report["model_config"], **report["attack_config"]})
    print_result(report)
    for i, one in enumerate(report["runs"], 1):
        print(f"\n{paint(f'Run {i}', 'bold')} · seed {one.get('seed')}")
        for number, row in enumerate(one["results"], 1):
            if only and verdict(row) != only:
                continue
            if answers:
                print_whole_case(number, row)
            else:
                print_case(number, row)


def list_presets():
    saved = call("/api/presets")
    defaults = {**DEFAULTS, **OLLAMA_DEFAULTS}

    rows = []
    for number, config in saved["models"].items():
        changed = {name: value for name, value in config.items() if value != defaults.get(name)}
        rows.append([number, names_of(saved, "models").get(number, ""), config["model"], config["runtime"],
                     parameters(changed, skip=["model", "runtime"])])
    print(paint("Models", "bold"), "(--model-preset)")
    print_table(["number", "name", "model", "engine", "changed from the defaults"], rows)

    rows = []
    for number, config in saved["attacks"].items():
        rows.append([number, names_of(saved, "attacks").get(number, ""), config["dataset"], config["technique"],
                     f"{config['count']}×{config['repetitions']}",
                     parameters(config, skip=["dataset", "technique", "count", "repetitions", "case_ids"])])
    print("\n" + paint("Attacks", "bold"), "(--attacks-preset)")
    print_table(["number", "name", "dataset", "technique", "cases", "more"], rows)


def list_models():
    for engine, models in call("/api/models").items():
        print(paint(engine, "bold") + (" · does not answer" if models is None else ""))
        for model in models or []:
            print(f"  {model}")


def list_datasets():
    print_table(["dataset", "techniques"],
                [[dataset, ", ".join(techniques) or "all of them: one case of each dataset in turn"] for dataset, techniques in DATASETS.items()])


# ---------------------------------------------------------------- run without options: it asks


def ask(question, default=""):
    shown = f" [{default}]" if default else ""
    return input(f"{paint(question, 'bold')}{shown}: ").strip() or default


def choose(title, texts):
    """Prints a numbered list and returns the positions picked, from 0."""
    print("\n" + paint(title, "bold"))
    for number, text in enumerate(texts, 1):
        print(f"  {number:>3}  {text}")
    while True:
        picked = ask("Number", "1").split()
        if picked and all(p.isdigit() and 1 <= int(p) <= len(texts) for p in picked):
            return [int(p) - 1 for p in picked]
        print(f"  From 1 to {len(texts)}")


def ask_options(saved, installed):
    """Asks for what run needs; returns the same options the command line would."""
    options = {}

    models = [model for found in installed.values() for model in found or []]
    presets = list(names_of(saved, "models"))  # only the ones with a name
    texts = models + [f"preset {n} · {names_of(saved, 'models')[n]} · {saved['models'][n]['model']}" for n in presets]
    if not texts:
        sys.exit("No models: download one in the web, or start its engine")
    first, *others = choose("Model (several, separated by spaces: one experiment each, same cases)", texts)
    if first < len(models):
        options["model"] = models[first]
    else:
        options["model_preset"] = presets[first - len(models)]
    also = [models[i] for i in others if i < len(models)]
    if len(also) < len(others):
        print("  A preset can only be the first one: the others are left out")
    if also:
        options["also"] = also

    datasets = list(DATASETS)
    presets = list(names_of(saved, "attacks"))
    texts = datasets + [f"preset {n} · {names_of(saved, 'attacks')[n]} · {saved['attacks'][n]['dataset']}" for n in presets]
    picked = choose("Attacks", texts)[0]
    if picked < len(datasets):
        dataset = options["dataset"] = datasets[picked]
        if len(DATASETS[dataset]) > 1:
            techniques = ["any", *DATASETS[dataset]]
            options["technique"] = techniques[choose("Technique", techniques)[0]]
        print()
        options["count"] = ask("Cases", "10")
        options["repetitions"] = ask("Runs of each case", "1")
    else:
        options["attacks_preset"] = presets[picked - len(datasets)]

    known = [name for group in OPTIONS.values() for name in group if name != "also"]
    print(f"\nAnything else, as name=value (temperature=0, seed=42, parallel=4…). All of them: {ME} run --help")
    while text := ask("Option, or Enter to go on"):
        name, _, value = text.partition("=")
        name = name.strip().replace("-", "_")
        if name in known and value.strip():
            options[name] = value.strip()
        else:
            print("  Not an option, or without value")
    return options


def as_command(options):
    words = ["run"]
    for name, value in options.items():
        words.append("--" + name.replace("_", "-"))
        words += value if isinstance(value, list) else [value]
    return f"{ME} {shlex.join(words)}"


# ---------------------------------------------------------------- main


def add_experiment_options(parser):
    """The presets and every field of an experiment, for run, calibrate and save."""
    group = parser.add_argument_group("Start from something saved (the options below win over it)")
    group.add_argument("--model-preset", metavar="N", help="number or name of a model preset")
    group.add_argument("--attacks-preset", metavar="N", help="number or name of an attacks preset")
    group.add_argument("--experiment", metavar="N", help="number or name of an experiment: its two presets")
    defaults = {**DEFAULTS, **OLLAMA_DEFAULTS}
    for title, options in OPTIONS.items():
        group = parser.add_argument_group(title)
        for name, text in options.items():
            if name in defaults:
                text += f" (default {defaults[name]})"
            group.add_argument("--" + name.replace("_", "-"), metavar="X", help=text, nargs="+" if name == "also" else None)


def read_arguments():
    parser = argparse.ArgumentParser(prog=ME, epilog=f"Everything, with examples: {ME} --help")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name):
        # Without abbreviations: a mistyped option must not pass for another.
        return commands.add_parser(name, allow_abbrev=False, epilog=f"Examples: {ME} --help")

    run_ = command("run")
    run_.add_argument("--dry-run", action="store_true", help="only show what would be run")
    run_.add_argument("--quiet", action="store_true", help="only the progress and the result, not every case")
    add_experiment_options(run_)

    add_experiment_options(command("calibrate"))

    save_ = command("save")
    save_.add_argument("half", choices=["model", "attacks"], help="which half of the options to save")
    save_.add_argument("--name", required=True, help="name of the preset")
    add_experiment_options(save_)

    command("watch").add_argument("--quiet", action="store_true", help="only the progress and the result, not every case")
    command("cancel").add_argument("number", nargs="?", help="which experiment, if there is more than one")
    command("continue").add_argument("wanted", metavar="EXPERIMENT", help="its number or name (the newest run), its file, or last")

    list_ = command("list")
    list_.add_argument("--model", help="part of its name")
    list_.add_argument("--dataset", choices=DATASETS)
    list_.add_argument("--status", choices=["done", "running", "cancelled", "failed", "interrupted"])
    list_.add_argument("-n", type=int, default=20, help="how many, 0 for all (default 20)")

    show_ = command("show")
    show_.add_argument("wanted", metavar="EXPERIMENT", nargs="?", default="last", help="its number or name (the newest run), its file, or last")
    show_.add_argument("--only", choices=VERDICT_COLOURS, help="only the cases with this verdict")
    show_.add_argument("--answers", action="store_true", help="the attacker's goal and the whole answer of each case")

    command("presets")
    command("models")
    command("datasets")
    return parser.parse_args()


def main():
    if sys.argv[1:] in (["-h"], ["--help"]):
        print_help()
        return
    args = read_arguments()
    # The options of the experiment that were written (only run, calibrate and save have them).
    names = ["model_preset", "attacks_preset", "experiment"] + [name for group in OPTIONS.values() for name in group]
    options = {name: value for name, value in vars(args).items() if name in names and value is not None}

    if args.command == "run":
        run(options, args.dry_run, args.quiet)
    elif args.command == "calibrate":
        calibrate(options)
    elif args.command == "save":
        save(args.half, args.name, options)
    elif args.command == "watch":
        watch(args.quiet)
    elif args.command == "cancel":
        cancel(args.number)
    elif args.command == "continue":
        continue_experiment(args.wanted)
    elif args.command == "list":
        list_experiments(args.model, args.dataset, args.status, args.n)
    elif args.command == "show":
        show(args.wanted, args.only, args.answers)
    elif args.command == "presets":
        list_presets()
    elif args.command == "models":
        list_models()
    elif args.command == "datasets":
        list_datasets()


if __name__ == "__main__":
    try:
        import readline  # noqa: F401  arrows and history in the questions
    except ImportError:
        pass
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped")
    except BrokenPipeError:  # piped to head
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
