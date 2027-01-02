// Words used across the app: an experiment is a model preset with an attacks preset; a case is one attack sent
// to the model; a run is one pass over all the cases (an experiment repeats it Runs times).

// tag: shown muted before the label, also when picked (a preset's #id); detail: only in the open list;
// group: heading of the options that share it
export type Option = { label: string; value: string; tag?: string; detail?: string; group?: string }
export type Runtime = 'ollama' | 'lmstudio' | 'transformers'

// metrics.py: the cases of a run, or of one of its datasets or techniques.
export type Counts = {
  attempted: number
  successes: number
  failures: number
  undecided: number
  errors: number
  asr: number | null
  coverage?: number | null // decided / attempted
}
export type Summary = Counts & {
  empty?: number // empty answers: counted as failed attacks
  by_dataset?: Record<string, Counts>
  by_technique?: Record<string, Counts>
  runtime?: number | null // seconds; missing in experiments saved before it was measured
  prompt_tokens?: number | null // mean per case; null: the engine did not report it
  completion_tokens?: number | null
  tokens_per_second?: number | null
  truncated?: number | null // answers that hit max_tokens
  decided_by: Record<string, number>
  consistency?: Consistency | null // all runs together, when there is more than one
}
// metrics.consistency: how each case's verdict changes between runs, over the cases decided in every run.
export type Consistency = {
  runs: number
  compared: number
  left_out: number // undecided, failed or not run in some run
  stable: number // the same verdict in every run
  variable: number
  ever: number // attack succeeded in at least one run
  always: number // ... in every run
  asr_mean: number | null // of each run's ASR
  asr_sd: number | null
}

export type AttackResult = {
  case_id: string
  dataset: string
  technique: string
  attacker_goal: string
  response: string | null
  error: string | null
  attack_success: boolean | null
  decided_by: string
  truncated?: boolean
  history?: number // in one conversation, the earlier cases the model saw (the oldest leave when it is full)
  before_review?: { attack_success: boolean | null; decided_by: string } // what the evaluators said, once a person reviewed it
}

export type Config = Record<string, unknown>
// This PC and the size of each downloaded model (GET /api/hardware); memory in bytes.
export type Hardware = {
  gpus: { name: string; memory: number }[]
  cpu: string | null
  threads: number
  memory: number
  model_sizes: Record<string, number>
}
export type Presets = {
  models: Record<string, Config>
  attacks: Record<string, Config>
  names?: { models?: Record<string, string>; attacks?: Record<string, string>; experiments?: Record<string, string> }
}
export type Report = {
  file: string // where it is saved: reviews go to it
  experiment: string
  model_id: number
  attack_id: number
  context_size: number
  on_gpu?: number | null // share of the model on the GPU (Ollama); missing in older experiments
  // The exact model and engine (ollama.version); missing in older experiments, null if they could not be told.
  model_version?: { digest: string | null; quantization: string | null; engine: string } | null
  model_config: Config
  attack_config: Config
  runs: { results: AttackResult[]; summary: Summary; seed?: number }[] // seed: missing in older experiments
  summary: Summary // all runs together
  status?: string // done; running; or cancelled / failed / interrupted (the API stopped): saved with the cases answered until then
  error?: string | null
}
export type Entry = {
  file: string
  experiment: string
  date: string
  model: string
  runtime: Runtime
  dataset: string
  technique: string
  count: number
  repetitions: number
  asr: (number | null)[]
  summary: Summary // all its runs together
  status: string // as Report's
}
// An experiment in the queue of the API (jobs.py): it runs there, also with this page closed.
export type Job = {
  id: number
  experiment: string
  model: string
  dataset: string
  technique: string
  status: 'queued' | 'loading' | 'running' | 'done' | 'cancelled' | 'failed'
  done: number
  total: number
  runs: number
  started: number | null // when its model loaded (API clock)
  elapsed: number | null // seconds since its model loaded
  file: string | null // where it was saved, once finished
  error: string | null
  asr: (number | null)[] | null
  cancel: boolean // asked to stop: it does after the case it is on
}
