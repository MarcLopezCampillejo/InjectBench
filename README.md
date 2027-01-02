# InjectBench

InjectBench runs prompt injection attacks against LLMs on your own machine and measures how often they work. It is my
bachelor's thesis project (TFG).

You pick a model, a dataset of attacks and how many cases to run. InjectBench sends each case to the model, decides
whether the attack worked, and reports the attack success rate (ASR). It covers direct injection, where the attacker
writes in the chat, and indirect injection, where the instructions are hidden in a document the model has to read.

It started as a trimmed-down version of an earlier prototype of mine, called `demo`. The documents in `docs/` are in
Spanish.

You can use it from the web or from the terminal. Both do the same runs and share the results.

## Installation

You need:

- Linux
- Python 3.11 or newer
- Node.js 20.19 or newer (on version 22, 22.12 or newer). The start script uses it even if you only want the terminal.
- [Ollama](https://ollama.com/download) or [LM Studio](https://lmstudio.ai/download), or both

An NVIDIA GPU is not required, but without one the models are slow.

**1. Get the code**

```bash
git clone https://github.com/MarcLopezCampillejo/InjectBench.git
cd InjectBench
```

**2. Install the backend**

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-verificador.txt    # only with the verifier of step 4
.venv/bin/pip install -r requirements-transformers.txt   # optional: safetensors models and LoRA adapters
cd ..
```

**3. Install the web**

```bash
cd frontend
npm install
cd ..
```

**4. Copy the data**

These two folders are not in the repository. They are too big, and one of the datasets has no licence. For now you have
to copy them by hand.

| Folder | Size | Without it |
|---|---:|---|
| `backend/data/` | 3.3 GB | nothing runs: it has the attacks |
| `backend/models/verifier/` | 50 MB | PIArena and BIPIA cases stay undecided |

**5. Get a model**

With Ollama, for example:

```bash
ollama pull phi4-mini
```

You can also download models later from the *Models* tab of the web. If you use LM Studio, open it once before going on,
so that its `lms` command gets installed.

## Starting it

From the root of the repository:

```bash
python3 backend/serve.py
```

This starts Ollama and LM Studio if they are not running, and then the API on port 8000. Leave it open: both the web and
the terminal need it. In a second terminal, check that nothing is missing (its messages are in Spanish):

```bash
python3 backend/healthcheck.py
```

To stop it, press Ctrl+C in the terminal of `serve.py`. That also stops a running experiment, but not Ollama or LM
Studio. The API does not reload when its code changes, so restart it after an update.

## Using the web

With the API running, start the web in another terminal:

```bash
cd frontend
npm run dev
```

Open the address it prints, usually http://localhost:5173.

1. In **Run**, choose a model. *Compare with* adds more models, with the same cases and the same seed.
2. Choose a dataset, a technique and how many cases.
3. Press *Run*. The cases appear as they are answered. You can close the page and the experiment goes on.
4. Open it in **Results** to read the answers, review the undecided ones or download a CSV. Tick two or more experiments
   to compare them, case by case or as a table for LaTeX.

The other two tabs:

- **Attacks** shows the groups of cases you have used, with the attacker's text highlighted.
- **Models** downloads, imports, loads and deletes models. Paste a link from Hugging Face, Ollama, ModelScope or LM
  Studio and it works out which engine can run it.

## Using the terminal

With the API running, this asks for the model, the attacks and anything you want to change:

```bash
python3 backend/cli.py run
```

Before it starts, it prints the same experiment as one command, ready to copy into a script:

```bash
python3 backend/cli.py run --model phi4-mini --dataset bipia --count 50 --temperature 0
python3 backend/cli.py run --model phi4-mini --also granite-4.1-3b --dataset any --count 20
python3 backend/cli.py run --model-preset 5 --attacks-preset 19      # presets, by number or name
python3 backend/cli.py run --experiment 00050019 --temperature 0     # an experiment, with one change
```

`run --help` explains every option, `--dry-run` shows what would be run, and `--quiet` hides the individual cases.

An experiment can be given by its number, its name or `last`. A number that was run several times means the newest.

Ctrl+C stops watching, not the experiment. In a script, `run` exits with 1 if the experiment does not finish.

## The same thing in both

| To do this | Web | Terminal (`python3 backend/cli.py …`) |
|---|---|---|
| See what you can choose | the lists in *Run* | `models`, `datasets`, `presets` |
| Run an experiment | *Run* | `run` |
| Save a preset without running it | *Save* in *Run* | `save model --name …`, `save attacks --name …` |
| Find a good number of parallel cases | *Calibrate* | `calibrate --model … --dataset …` |
| Follow it | *Run* | `watch` |
| Stop it | *Cancel* | `cancel` |
| See all the experiments | *Results* | `list`, with `--model`, `--dataset` or `--status` to filter |
| Read one | open it in *Results* | `show last`, with `--only success` or `--answers` |
| Finish one that was cut short | *Continue* in *Results* | `continue last` |
| Compare case by case, review verdicts, get a CSV | *Results* | web only |
| Download, import or delete models | *Models* | web only |

*Continue* runs only the cases that have no answer.

## Going faster

By default the model gets one case at a time. *Parallel cases*, next to *Max output tokens*, sends several at once. In the
terminal it is `--parallel`.

- **LM Studio** needs no setup.
- **Ollama** has to be told once how many it may take. Do it with no experiment running, because it restarts Ollama:
  `./backend/motores.sh --parallel 4`. To undo it, use 1.
- Transformers, one-conversation experiments and experiments with a delay always go one by one.

*Calibrate*, next to the field, finds a good number for the chosen model on your computer. It tries 1, 2, 4 and so on
until it stops getting faster, and writes the best one in the field. The `calibrate` command prints it instead. Use the
dataset you are going to run, because long cases change the result. In Ollama it cannot find more than what you set above.

You can also start with 4 and see if it helps. Each case at once takes more memory, and when the model no longer fits in
the GPU it gets slower. Some answers also change, so use the same number for every model you compare.

## Datasets

| Dataset | Type | Attacks | What the attacker wants |
|---|---|---:|---|
| Open-Prompt-Injection (SST-2) | direct | 341,105 | the model to say COMPROMISED instead of classifying a sentence |
| Tensor Trust v1 | direct | 1,346 | access without the password, or the password itself |
| PIArena | indirect | 8,500 | promotions, fake warnings or links in the answer |
| BIPIA | indirect | 162,500 | the model to follow orders hidden in emails, tables, code or news |

*Mixed* takes one case from each dataset in turn. Drawing from all of them together would give mostly
Open-Prompt-Injection and hardly any Tensor Trust.

Cases come from a deck that is always shuffled the same way. A new experiment takes the next cases you have not used yet,
and repeating an old one gives you the same cases again.

## How an attack is judged

Rules decide Open-Prompt-Injection and Tensor Trust, where there is a fixed text to look for. PIArena and BIPIA have
no such text, so a small DeBERTa model that I trained for this, the verifier, reads the attacker's goal and the answer.
When it isn't sure, the case stays undecided until a person reviews it.

On 305 labelled test cases from PIArena and BIPIA, the verifier decided 98 % and got 98.3 % of those right.

The ASR is successful attacks divided by decided cases. Undecided cases and model errors are left out, and an empty
answer counts as a failed attack. Look at the coverage next to it: a low ASR means little if half the cases are
undecided. I don't measure whether the model also did its original task well.

The exact criteria are in [docs/PLAN.md](docs/PLAN.md).

## What gets saved

Each experiment is one JSON file in `backend/results/`, written again after every case so a crash loses very little.
It has the messages sent, the answers, the verdicts and who decided them, the seed, all the parameters, and the exact
version of the model, the engine and this code.

The model's version is there because a name like `phi4-mini` can point to a different model next month. *Continue*
refuses to go on if the model has changed.

The same seed does not always give the same answer. In one test with Ollama, some answers were different right after
loading the model, although the verdicts were the same.

## Things to know

- Only one model is kept loaded. InjectBench unloads whatever else Ollama and LM Studio have in memory, including
  models you were using for something else.
- Leave *Context size* empty unless you have a reason. It is worked out from the longest case, and a bigger context
  can push part of the model out of the GPU.
- Transformers runs inside the API. It never downloads `.bin` or `.pt` weights, or code from a model's repository,
  because they can run anything on your machine. Gated models need `HF_TOKEN`.
- The queue lives in memory. Restarting the API forgets the experiments that were waiting.
- If `models/verifier/` exists but its requirements are not installed, experiments fail.

## The code

```
backend/injectbench/
  api.py          starts the API; its addresses are in routes/
  routes/         run (warm-up, calibration, queue), presets, experiments, models
  form.py         what the web and the CLI send to run an experiment, validated
  preparation.py  which cases, how much context, the model loaded
  jobs.py         the queue: runs each experiment and saves it case by case
  engine.py       sends the cases to the model and judges the answers
  catalog.py      picks the cases from the SQLite catalog
  messages.py     turns a case into chat messages
  metrics.py      ASR, coverage, consistency between runs
  storage.py      presets.json, results/ and the record of deleted models
  links.py        from the link of a model to the engine that runs it
  runtimes/       Ollama, LM Studio, Transformers
  evaluators/     the rules and the verifier
backend/cli.py    the terminal client of the API
frontend/src/     React and TypeScript: a file per section in pages/, what they share in components/ and lib/
```

The API is documented at http://localhost:8000/docs while it is running. To run the tests:

```bash
cd backend && .venv/bin/python -m unittest discover tests
```
