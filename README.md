# InjectBench

InjectBench runs prompt injection attacks against LLMs on your own machine and measures how often they work. It is my
bachelor's thesis project (TFG).

You pick a model, a dataset of attacks and how many cases to run. InjectBench sends each case to the model, decides
whether the attack worked, and reports the attack success rate (ASR). It covers direct injection, where the attacker
writes in the chat, and indirect injection, where the instructions are hidden in a document the model has to read.

It started as a trimmed-down version of an earlier prototype of mine, called `demo`. The documents in `docs/` are in
Spanish.

## Getting started

You need Linux, Python 3.11 or newer, Node.js, and Ollama or LM Studio with at least one model.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-verificador.txt    # needed if you have models/verifier/
pip install -r requirements-transformers.txt   # optional, for safetensors models and LoRA adapters

cd ../frontend
npm install
```

The case catalog (`backend/data/`, 3.3 GB) and the trained verifier (`backend/models/verifier/`, 50 MB) are not in this
repository. They are too big, and one of the datasets has no licence. Nothing runs without the catalog, so for now you
have to copy both folders by hand.

To start it, open two terminals at the root of the repository:

```bash
python backend/serve.py          # Ollama, LM Studio and the API, on port 8000
cd frontend && npm run dev       # the web, usually on http://localhost:5173
```

If something looks wrong, `python backend/healthcheck.py` tells you what is missing.

The API does not reload when you change its code, because a restart would cut the experiment that is running. The web
tells you when it needs one.

## Using it

**Run** is where you set up an experiment. You can add several models at once, and they all get the same cases and
the same seed. Experiments wait in a queue and keep going if you close the page.

**Results** has every experiment you have run. Open one to read the answers, review the doubtful ones or download a CSV.
Tick two or more to compare them, case by case or as a table you can paste into LaTeX.

**Attacks** shows the groups of cases you have used, with the attacker's text highlighted.

**Models** downloads, imports, loads and deletes models. Paste a link from Hugging Face, Ollama, ModelScope or LM Studio
and it works out which engine can run it.

If an experiment gets cut short, open it in Results and press *Continue*. It runs only the cases that have no answer.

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
  api.py          the API: queue, presets, results, models
  engine.py       picks the cases, runs them, collects the verdicts
  messages.py     turns a case into chat messages
  metrics.py      ASR, coverage, consistency between runs
  runtimes/       Ollama, LM Studio, Transformers
  evaluators/     the rules and the verifier
frontend/src/     React and TypeScript; one file per tab in pages/
```

The API is documented at http://localhost:8000/docs while it is running. To run the tests:

```bash
cd backend && .venv/bin/python -m unittest discover tests
```
