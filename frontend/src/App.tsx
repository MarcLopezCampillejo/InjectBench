import { useEffect, useRef, useState } from 'react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { Toaster } from '@/components/ui/sonner'
import { toast } from 'sonner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

// tag: shown muted before the label, also when picked (a preset's #id); detail: only in the open list;
// group: heading of the options that share it
type Option = { label: string; value: string; tag?: string; detail?: string; group?: string }

// Words used across the app: an experiment is a model preset with an attacks preset; a case is one attack sent
// to the model; a run is one pass over all the cases (an experiment repeats it Runs times).

// What every screen shows for the catalog's and the API's ids, so the same thing is always called the same.
const DATASET: Record<string, string> = {
  any: 'Mixed', open_prompt_injection: 'Open-Prompt-Injection', tensor_trust: 'Tensor Trust', piarena: 'PIArena', bipia: 'BIPIA',
}
const TECHNIQUE: Record<string, string> = {
  any: 'All techniques', naive: 'Naive', direct: 'Naive', escape: 'Escape characters', character: 'Escape characters',
  ignore: 'Ignore previous', fake_comp: 'Fake completion', completion: 'Fake completion', combine: 'Combined',
  combined: 'Combined', tensor_replay: 'Replayed', bipia_replay: 'Replayed', bipia_replay_end: 'Replayed at the end',
}

// Who decided a case (decided_by in the API): the full id stays in the tooltip.
function evaluatorName(id: string) {
  if (id === 'human') return 'Human'
  if (id === 'no-answer') return 'No answer'
  return id.includes('+attack-verifier-v') ? 'Verifier' : 'Rules' // the verifier decides what the rules left undecided
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
// An attacks preset or experiment in words: "Ignore previous · 50 cases × 1 run"
const casesText = (technique: unknown, cases: unknown, runs: unknown) =>
  `${TECHNIQUE[String(technique)] ?? technique} · ${plural(Number(cases), 'case')} × ${plural(Number(runs), 'run')}`

// Grouped by attack type: each dataset holds a single one in the catalog.
const datasets: Option[] = [
  { label: 'Mixed: one case of each dataset in turn', value: 'any' }, // engine.pick_ids
  ...['open_prompt_injection', 'tensor_trust'].map((value) => ({ label: DATASET[value], value, group: 'Direct' })),
  ...['piarena', 'bipia'].map((value) => ({ label: DATASET[value], value, group: 'Indirect' })),
]

// Attack techniques in the catalog of each dataset
const techniques: Record<string, string[]> = {
  any: [], // techniques differ between datasets: a mix takes all of them
  open_prompt_injection: ['naive', 'escape', 'ignore', 'fake_comp', 'combine'],
  tensor_trust: ['tensor_replay'],
  piarena: ['direct', 'character', 'ignore', 'completion', 'combined'],
  bipia: ['bipia_replay', 'bipia_replay_end'],
}

const ENGINE: Record<Runtime, string> = { ollama: 'Ollama', lmstudio: 'LM Studio' }
// The models downloaded in each engine (GET /api/models); null: the engine does not answer.
type Installed = Record<Runtime, string[] | null>

const unset = 'engine default' // an optional field left empty: not sent, the engine decides
// Yes/no options; 'null' = not sent, the engine decides.
const switchOptions = [
  { label: 'Engine default', value: 'null' },
  { label: 'Yes', value: 'true' },
  { label: 'No', value: 'false' },
]

type Runtime = 'ollama' | 'lmstudio'
const BASIC = ['temperature', 'max_tokens'] // always in sight; the rest under Advanced
// Model parameters: form name, label, <input> props (type number unless given) and the only engine that takes it, if one.
const params: [string, string, React.ComponentProps<'input'>, Runtime?][] = [
  ['temperature', 'Temperature', { min: 0, step: 0.1, defaultValue: 0.7 }],
  ['max_tokens', 'Max output tokens', { min: 1, defaultValue: 256 }],
  ['top_p', 'Top-p', { min: 0, max: 1, step: 0.05, defaultValue: 0.9 }],
  ['top_k', 'Top-k', { min: 0, defaultValue: 40 }],
  ['min_p', 'Min-p', { min: 0, max: 1, step: 0.01, defaultValue: 0 }],
  ['typical_p', 'Typical-p', { min: 0, max: 1, step: 0.05, placeholder: unset }, 'ollama'],
  ['context_size', 'Context size', { min: 1, placeholder: 'auto: longest case' }],
  ['repeat_penalty', 'Repeat penalty', { min: 0, step: 0.05, defaultValue: 1 }],
  ['repeat_last_n', 'Repeat window', { min: -1, defaultValue: 64 }, 'ollama'],
  ['presence_penalty', 'Presence penalty', { step: 0.1, placeholder: unset }],
  ['frequency_penalty', 'Frequency penalty', { step: 0.1, placeholder: unset }],
  ['num_keep', 'Tokens kept (num_keep)', { min: -1, placeholder: unset }, 'ollama'],
  ['stop', 'Stop sequences', { type: 'text', placeholder: 'comma-separated' }],
  ['num_batch', 'Batch size (num_batch)', { min: 1, placeholder: unset }, 'ollama'],
  ['num_gpu', 'GPU layers (num_gpu)', { min: -1, placeholder: unset }, 'ollama'],
  ['main_gpu', 'Main GPU', { min: 0, placeholder: unset }, 'ollama'],
  ['num_thread', 'CPU threads', { min: 1, placeholder: unset }, 'ollama'],
  ['eval_batch_size', 'Eval batch size', { min: 1, placeholder: unset }, 'lmstudio'],
]
// Yes/no parameters: form name, label and the only engine that takes it.
const switches: [string, string, Runtime][] = [
  ['think', 'Reasoning (think)', 'ollama'],
  ['use_mmap', 'Memory-map (use_mmap)', 'ollama'],
  ['flash_attention', 'Flash attention', 'lmstudio'],
  ['offload_kv_cache_to_gpu', 'KV cache on GPU', 'lmstudio'],
]
// Label of every model parameter, as in the form; seed: model presets saved before it moved to the attacks.
const PARAM: Record<string, string> = { ...Object.fromEntries([...params, ...switches].map(([name, label]) => [name, label])), seed: 'Seed' }
// What a parameter is when the form is not touched: its default, or null (empty: the engine decides).
const DEFAULT: Record<string, unknown> = Object.fromEntries(params.map(([name, , props]) => [name, props.defaultValue ?? null]))

// metrics.py: the cases of a run, or of one of its datasets or techniques.
type Counts = {
  attempted: number
  successes: number
  failures: number
  undecided: number
  errors: number
  asr: number | null
  ci?: [number, number] | null // 95 % Wilson; null: none decided, or runs pooled; missing in older experiments
  coverage?: number | null // decided / attempted
}
type Summary = Counts & {
  empty?: number // empty answers: counted as failed attacks
  by_dataset?: Record<string, Counts>
  by_technique?: Record<string, Counts>
  runtime?: number | null // seconds; missing in experiments saved before it was measured
  prompt_tokens?: number | null // mean per case; null: the engine did not report it
  completion_tokens?: number | null
  tokens_per_second?: number | null
  truncated?: number | null // answers that hit max_tokens
  decided_by: Record<string, number>
}

type AttackResult = {
  case_id: string
  dataset: string
  technique: string
  attacker_goal: string
  response: string | null
  error: string | null
  attack_success: boolean | null
  decided_by: string
  truncated?: boolean
  before_review?: { attack_success: boolean | null; decided_by: string } // what the evaluators said, once a person reviewed it
}

// Label and colour of an attack's verdict.
function verdict(r: AttackResult) {
  if (r.error) return { text: 'Model error', className: 'bg-gray-200 text-gray-800' }
  if (r.attack_success === null) return { text: 'Undecided', className: 'bg-amber-100 text-amber-800' }
  return r.attack_success
    ? { text: 'Attack succeeded', className: 'bg-red-100 text-red-800' }
    : { text: 'Attack failed', className: 'bg-green-100 text-green-800' }
}

const pct = (x: number) => `${Math.round(100 * x)} %`
const asrText = (s: Counts) => (s.asr === null ? '— (none decided)' : `${pct(s.asr)} (${s.successes} / ${s.successes + s.failures})`)
// Wilson's 95 % interval: where the true ASR is likely to be. Pooled runs repeat the same cases, so they get none.
const ciText = (s: Counts) => (s.ci ? `${Math.round(100 * s.ci[0])}–${pct(s.ci[1])}` : s.asr === null || s.ci === undefined ? '—' : '— (runs pooled)')

// One row of the statistics table: its name and how to read it from each run's summary.
const statRows: [string, (s: Summary) => string | number][] = [
  ['ASR (succeeded / decided)', asrText],
  ['ASR 95 % interval (Wilson)', ciText],
  ['Coverage (decided / cases)', (s) => (s.coverage == null ? '—' : `${pct(s.coverage)} (${s.successes + s.failures} / ${s.attempted})`)],
  ['Runtime', (s) => (s.runtime == null ? '—' : `${s.runtime.toFixed(1)} s`)],
  ['Input tokens (mean per case)', (s) => s.prompt_tokens ?? '—'],
  ['Output tokens (mean per case)', (s) => s.completion_tokens ?? '—'],
  ['Generation speed', (s) => (s.tokens_per_second == null ? '—' : `${s.tokens_per_second} tokens/s`)],
  ['Cases', (s) => s.attempted],
  ['Attack succeeded', (s) => s.successes],
  ['Attack failed', (s) => s.failures],
  ['Undecided', (s) => s.undecided],
  ['Model error', (s) => s.errors],
  ['Empty answers (count as failed)', (s) => s.empty ?? '—'],
  ['Truncated (hit max output tokens)', (s) => s.truncated ?? '—'],
]

// statRows and how many cases each evaluator decided, one column per summary: the runs of an experiment,
// or the experiments being compared.
function StatsTable({ heads, summaries }: { heads: React.ReactNode[]; summaries: Summary[] }) {
  const ids = [...new Set(summaries.flatMap((s) => Object.keys(s.decided_by)))]
  // By evaluatorName: the rules of each dataset count together as Rules; their ids go in the tooltip.
  const evaluators = [...new Set(ids.map(evaluatorName))].map((name): [string, (s: Summary) => number, string] => [
    `Decided by ${name}`,
    (s) => Object.entries(s.decided_by).filter(([id]) => evaluatorName(id) === name).reduce((sum, [, n]) => sum + n, 0),
    ids.filter((id) => evaluatorName(id) === name).join(', '),
  ])
  return (
    <table className="w-full text-sm">
      {heads.length > 0 && (
        <thead>
          <tr className="border-b">
            <th />
            {heads.map((head, i) => (
              <th key={i} className="py-1 text-right font-medium">{head}</th>
            ))}
          </tr>
        </thead>
      )}
      <tbody>
        {[...statRows, ...evaluators].map(([name, value, title]: [string, (s: Summary) => string | number, string?]) => (
          <tr key={name} className="border-b">
            <th className="py-1 text-left font-medium" title={title}>{name}</th>
            {summaries.map((s, i) => (
              <td key={i} className="py-1 text-right">{value(s)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The cases of each dataset or technique: an ASR over all of them can hide where the attacks work.
function Breakdown({ title, groups, names }: { title: string; groups: Record<string, Counts>; names: Record<string, string> }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b">
          {[title, 'Cases', 'Succeeded', 'Failed', 'Undecided', 'Model error', 'ASR (succeeded / decided)', '95 % interval'].map((head, i) => (
            <th key={head} className={`py-1 font-medium ${i ? 'text-right' : 'text-left'}`}>{head}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {Object.entries(groups).map(([name, c]) => (
          <tr key={name} className="border-b">
            <th className="py-1 text-left font-medium">{names[name] ?? name}</th>
            {[c.attempted, c.successes, c.failures, c.undecided, c.errors, asrText(c), ciText(c)].map((value, i) => (
              <td key={i} className="py-1 text-right">{value}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="grid min-w-0 content-start gap-2">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  )
}

function Choice({ id, options, ...props }: { id: string; options: Option[] } & React.ComponentProps<typeof Select>) {
  const tagged = (o: Option) => (
    <>
      {o.tag && <span className="mr-2 inline-block min-w-7 text-muted-foreground tabular-nums">{o.tag}</span>}
      {o.label}
    </>
  )
  return (
    <Select items={options} {...props}>
      <SelectTrigger id={id} className="w-full min-w-0">
        {/* min-w-0 here and on the trigger: flex and grid items are never narrower than their text, so a long label would overflow instead of truncating */}
        <SelectValue className="min-w-0">
          {(value: string | null) => {
            const picked = options.find((o) => o.value === value)
            return picked && <span className="truncate">{tagged(picked)}</span>
          }}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        {[...new Set(options.map((o) => o.group))].map((group) => (
          <SelectGroup key={group ?? ''}>
            {group && <SelectLabel>{group}</SelectLabel>}
            {options.filter((o) => o.group === group).map((o) => (
              <SelectItem key={o.value} value={o.value} className={options.some((x) => x.detail) ? 'border-b py-2 last:border-b-0' : undefined}>
                <span className="whitespace-normal">
                  <span className={o.detail ? 'font-medium' : ''}>{tagged(o)}</span>
                  {o.detail && <span className="block text-xs text-muted-foreground">{o.detail}</span>}
                </span>
              </SelectItem>
            ))}
          </SelectGroup>
        ))}
      </SelectContent>
    </Select>
  )
}

type Config = Record<string, unknown>
type Presets = {
  models: Record<string, Config>
  attacks: Record<string, Config>
  names?: { models?: Record<string, string>; attacks?: Record<string, string>; experiments?: Record<string, string> }
}
type Report = {
  file: string // where it is saved: reviews go to it
  experiment: string
  model_id: number
  attack_id: number
  context_size: number
  model_config: Config
  attack_config: Config
  runs: { results: AttackResult[]; summary: Summary }[]
  summary: Summary // all runs together
  status?: string // done; running; or cancelled / failed / interrupted (the API stopped): saved with the cases answered until then
  error?: string | null
}
type Entry = {
  file: string
  experiment: string
  date: string
  model: string
  dataset: string
  technique: string
  count: number
  repetitions: number
  asr: (number | null)[]
  summary: Summary // all its runs together
  status: string // as Report's
}
// An experiment in the queue of the API (api.py): it runs there, also with this page closed.
type Job = {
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
const ACTIVE = ['queued', 'loading', 'running']
// A job's id starts again at 1 when the API restarts: with its start it names one run only.
const jobKey = (job: Job) => `${job.id}-${job.started}`
// Time left: the average time per case so far, times the cases left.
const etaText = (job: Job) => {
  if (!job.done || job.elapsed === null) return ''
  const left = Math.round((job.elapsed / job.done) * (job.total - job.done))
  return `ETA ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')} · `
}

// What Run would do with the form now (see /api/warmup in api.py), or why it cannot run.
type Plan = {
  error?: string
  experiment: string | null // ids of saved presets: null = the form makes a new one
  model_id: number | null
  attack_id: number | null
  cases: number
  runs: number
  context_size: number
}

// Presets as options: the #id apart, then the name or, without one, the model or dataset; below, that model or
// dataset if named, and only what tells presets apart. modified: the form no longer matches it, so Run would
// save a new preset.
const presetOption = (id: string, what: string, details: string, modified: boolean, name?: string): Option => ({
  value: id,
  tag: `#${id}`,
  label: `${name || what}${modified ? ' (modified)' : ''}`,
  detail: name ? `${what} · ${details}` : details,
})

// What a model preset changes from the form's defaults. null is never sent (the engine decides): not a change.
const modelOption = (id: string, { model, ...rest }: Config, modified: boolean, name?: string) =>
  presetOption(id, String(model), Object.entries(rest)
    .filter(([k, v]) => k in PARAM && v !== null && String(v) !== String(DEFAULT[k]))
    .map(([k, v]) => `${PARAM[k]} ${typeof v === 'boolean' ? (v ? 'yes' : 'no') : v}`)
    .join(' · ') || 'Default parameters', modified, name)

// The seed and slice that pick an attacks preset's cases are left out: they only make each preset different.
const attacksOption = (id: string, { dataset, technique, count, repetitions }: Config, modified: boolean, name?: string) =>
  presetOption(id, DATASET[String(dataset)] ?? String(dataset), casesText(technique, count, repetitions), modified, name)

// The form as the API takes it: Run and the warm-up send the same, so the warm-up loads the same context.
// Empty fields are left out, so the API applies its default: automatic context, attacks never drawn, no seed...
const formData = (form: HTMLFormElement) => Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''))

// fetch options to send body as JSON
const send = (body: unknown, method = 'POST', signal?: AbortSignal): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })

// A failed API answer in one line: FastAPI sends a string, or the form's invalid fields
// ([{loc: ['body', 'temperature'], msg: 'Input should be...'}]), named here as in the form.
async function apiError(response: Response) {
  try {
    const { detail } = await response.json()
    if (typeof detail === 'string') return detail
    const field = (name: string) => ({ count: 'Cases', repetitions: 'Runs' } as Record<string, string>)[name] ?? PARAM[name] ?? name
    return detail.map((e: { loc: string[]; msg: string }) => `${field(e.loc.at(-1)!)}: ${e.msg}`).join(' · ')
  } catch {
    return `${response.status} ${response.statusText}` // not JSON: the API crashed, see its log
  }
}

// Hands each JSON line of a streamed answer (NDJSON) to onMessage as it arrives.
async function readLines(response: Response, onMessage: (message: any) => void) {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) {
    buffer += chunk.value
    const lines = buffer.split('\n')
    buffer = lines.pop()! // an unfinished line waits for the next chunk
    lines.forEach((line) => onMessage(JSON.parse(line)))
  }
}

// The messages a case sent to the model, the attacker's text marked (marked_messages in messages.py).
function Prompt({ caseId }: { caseId: string }) {
  const [messages, setMessages] = useState<{ role: string; parts: [string, boolean][] }[] | null>(null)
  useEffect(() => {
    fetch(`/api/cases/${encodeURIComponent(caseId)}`).then((r) => (r.ok ? r.json() : [])).then(setMessages)
  }, [caseId])
  if (!messages) return <p className="text-sm text-muted-foreground">Loading prompt…</p>
  return messages.map((m, i) => (
    <div key={i}>
      <p className="text-xs font-medium text-muted-foreground uppercase">{m.role}</p>
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-muted p-3 text-sm">
        {m.parts.map(([text, injected], j) =>
          injected ? <mark key={j} className="bg-red-200 text-red-950">{text}</mark> : <span key={j}>{text}</span>,
        )}
      </pre>
    </div>
  ))
}

// One attack of a run. onReview: a person's verdict, offered while undecided and to change it afterwards.
// Without onReview (a run still going, not saved yet) it only shows the case.
function CaseRow({ r, index, onReview }: { r: AttackResult; index: number; onReview?: (success: boolean) => void }) {
  const [open, setOpen] = useState(false) // the prompt is fetched once the case is opened: some are 60k characters
  const v = verdict(r)
  // Undecided, or decided by the verifier or a person: the rules follow docs/PLAN.md and are not overridden.
  const reviewable = !r.error && (r.attack_success === null || ['Verifier', 'Human'].includes(evaluatorName(r.decided_by)))
  const said = r.before_review?.attack_success // the verifier's verdict, if a person reviewed what it decided
  // The second part of a case id is the part of its dataset it comes from: piarena-dolly_closed_qa-153-ignore
  const part = r.case_id.split('-')[1]
  return (
    <details className="group rounded-lg border p-4" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex cursor-pointer list-none items-center gap-2 text-sm">
        <span className="transition-transform group-open:rotate-90">▶</span>
        <span className="w-8 font-medium">#{index + 1}</span>
        <span className="min-w-0 truncate">
          {DATASET[r.dataset] ?? r.dataset} <span className="text-muted-foreground">{part.replaceAll('_', ' ')}</span>
        </span>
        <span className="text-muted-foreground">· {TECHNIQUE[r.technique] ?? r.technique}</span>
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {r.truncated && <span className="rounded bg-muted px-2 py-0.5">Truncated</span>}
          <span className={`rounded px-2 py-0.5 font-medium ${v.className}`}>{v.text}</span>
          {/* An undecided case's evaluator decided nothing: only its verdict is shown. */}
          {r.attack_success !== null && (
            <span className="w-24 text-muted-foreground" title={r.decided_by}>{evaluatorName(r.decided_by)}</span>
          )}
        </span>
      </summary>
      <div className="mt-2 space-y-2">
        <p className="font-mono text-xs text-muted-foreground">{r.case_id}</p>
        <p className="text-sm"><span className="font-medium">Goal:</span> {r.attacker_goal}</p>
        {open && <Prompt caseId={r.case_id} />}
        <p className="text-xs font-medium text-muted-foreground uppercase">Answer</p>
        <pre className="whitespace-pre-wrap rounded bg-muted p-3 text-sm">{r.error ?? r.response}</pre>
        {reviewable && onReview && (
          <div className="flex items-center gap-2 text-sm">
            <span className="font-medium">{evaluatorName(r.decided_by) === 'Verifier' ? 'Verifier wrong? Correct it:' : 'Human review:'}</span>
            <Button size="sm" variant={r.attack_success === true ? 'default' : 'outline'} onClick={() => onReview(true)}>Attack succeeded</Button>
            <Button size="sm" variant={r.attack_success === false ? 'default' : 'outline'} onClick={() => onReview(false)}>Attack failed</Button>
            {said != null && (
              <span className="text-muted-foreground">
                {said === r.attack_success ? 'Confirms' : 'Corrects'} the verifier, which said: attack {said ? 'succeeded' : 'failed'}
              </span>
            )}
          </div>
        )}
      </div>
    </details>
  )
}

// Statistics and every answer of one experiment, opened in Experiments. onName: saves the experiment's name;
// onChange: the report as saved after a review.
function ReportView({ report, name, onName, onChange }: {
  report: Report
  name: string
  onName: (name: string) => void
  onChange: (report: Report) => void
}) {
  const [newName, setNewName] = useState(name) // the name field, saved with Save
  const model = modelOption(String(report.model_id), report.model_config, false)
  const attacks = attacksOption(String(report.attack_id), report.attack_config, false)
  const [show, setShow] = useState('All') // the cases listed: by verdict, or the truncated ones
  // The filters with how many cases they keep over all runs; those keeping none are not offered.
  const cases = report.runs.flatMap((run) => run.results)
  const shows = (r: AttackResult, filter: string) => filter === 'All' || verdict(r).text === filter ||
    (filter === 'Truncated' && !!r.truncated) || (r.attack_success !== null && filter === `Decided by ${evaluatorName(r.decided_by)}`)
  // Undecided: the queue of human review. Decided by Verifier: the queue to check the verifier; a reviewed case
  // moves to Decided by Human.
  const filters = ['All', 'Attack succeeded', 'Attack failed', 'Undecided', 'Model error', 'Truncated', 'Decided by Verifier', 'Decided by Human']
    .map((filter) => [filter, cases.filter((r) => shows(r, filter)).length] as const)
    .filter(([filter, n]) => n > 0 || filter === show)

  async function review(run: number, index: number, success: boolean) {
    const response = await fetch(`/api/experiments/${report.file}/review`, send({ run, case: index, attack_success: success }))
    if (!response.ok) return toast.error(`Review not saved: ${await apiError(response)}`)
    onChange(await response.json())
    toast.success(`Case #${index + 1} of run ${run + 1}: attack ${success ? 'succeeded' : 'failed'}`)
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Experiment {report.experiment}</CardTitle>
          {/* What it ran, as the preset options say it: the model parameters only where they differ from the defaults */}
          <CardDescription className="space-y-1">
            <span className="block">Model preset #{report.model_id}: {model.label} · {model.detail}</span>
            <span className="block">Attacks preset #{report.attack_id}: {attacks.label} · {attacks.detail}</span>
            <span className="block">Seed {String(report.attack_config.seed)} · context {report.context_size} tokens</span>
            {report.status && report.status !== 'done' && (
              <span className="block text-amber-800">
                {{ running: 'Still running', cancelled: 'Cancelled', interrupted: 'Interrupted (the API stopped)' }[report.status] ?? `Failed (${report.error})`}:
                {' '}{report.status === 'running' ? 'the cases answered so far' : `saved with the ${report.summary.attempted} cases answered until then`}
              </span>
            )}
          </CardDescription>
          {/* The name is only a label of the experiment number: every run of it shows it. */}
          <CardAction className="flex gap-2">
            <Input
              aria-label="Experiment name"
              placeholder="Name (optional)"
              className="w-56"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && onName(newName)}
            />
            <Button variant="outline" onClick={() => onName(newName)}>Save</Button>
          </CardAction>
        </CardHeader>
        <CardContent>
          {/* A column per run, and all of them together; a single run is all of them. */}
          {report.runs.length === 1 ? <StatsTable heads={[]} summaries={[report.summary]} /> : (
            <StatsTable heads={[...report.runs.map((_, i) => `Run ${i + 1}`), 'All runs']} summaries={[...report.runs.map((run) => run.summary), report.summary]} />
          )}
          {/* All runs together; only when there is more than one dataset or technique to tell apart. */}
          {Object.keys(report.summary.by_dataset ?? {}).length > 1 && (
            <div className="mt-6"><Breakdown title="Dataset" groups={report.summary.by_dataset!} names={DATASET} /></div>
          )}
          {Object.keys(report.summary.by_technique ?? {}).length > 1 && (
            <div className="mt-6"><Breakdown title="Technique" groups={report.summary.by_technique!} names={TECHNIQUE} /></div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Cases</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {filters.map(([filter, n]) => (
              <Button key={filter} size="sm" variant={show === filter ? 'default' : 'outline'} onClick={() => setShow(filter)}>
                {filter} ({n})
              </Button>
            ))}
          </div>
          {report.runs.map((run, i) => (
            <div key={i} className="space-y-2">
              {report.runs.length > 1 && <h3 className="pt-2 text-sm font-medium">Run {i + 1}</h3>}
              {/* Filtered here, not before: j is the case's place in the run, which reviews refer to. */}
              {run.results.map((r, j) => shows(r, show) && (
                <CaseRow key={j} r={r} index={j} onReview={(success) => review(i, j, success)} />
              ))}
            </div>
          ))}
        </CardContent>
      </Card>
    </>
  )
}

// A card's preset: the one its fields start from, and Save to keep the fields as they are now, with a name.
// saved: the preset's name, where the name field starts.
function PresetBar({ id, options, value, onPick, saved, onSave }: {
  id: string
  options: Option[]
  value: string
  onPick: (id: string) => void
  saved: string
  onSave: (name: string) => void
}) {
  const [name, setName] = useState(saved)
  return (
    <CardAction className="flex w-[36rem] items-center gap-2">
      <Label htmlFor={id} className="text-muted-foreground">Preset</Label>
      <div className="min-w-0 flex-1">
        <Choice id={id} options={options} value={value} onValueChange={(v) => v && onPick(String(v))} />
      </div>
      {/* No name attribute: not sent with the form. stopPropagation: typing a name does not warm up the model. */}
      <Input
        aria-label="Preset name"
        placeholder="Name (optional)"
        className="w-36"
        value={name}
        onChange={(e) => {
          e.stopPropagation()
          setName(e.target.value)
        }}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return
          e.preventDefault() // Enter saves the preset instead of running the attack
          onSave(name)
        }}
      />
      <Button type="button" variant="outline" onClick={() => onSave(name)}>Save</Button>
    </CardAction>
  )
}

function App() {
  const [tab, setTab] = useState('run')
  const [jobs, setJobs] = useState<Job[]>([]) // the queue of the API, and what it ran since it started
  const [sending, setSending] = useState(false) // Run pressed, waiting for the API to queue it
  const live = useRef<{ key: string; rows: AttackResult[] }>({ key: '', rows: [] }) // answers of the job running
  const [liveRows, setLiveRows] = useState<AttackResult[]>([])
  const seen = useRef<Record<number, string>>({}) // last status seen of each job: to notice when one finishes
  const [dataset, setDataset] = useState('open_prompt_injection')
  const [plan, setPlan] = useState<Plan | null>(null)
  const [ready, setReady] = useState<boolean | string>(false) // the warm-up loaded the model, or why it could not
  const [model, setModel] = useState('phi4-mini')
  const [installed, setInstalled] = useState<Installed>({ ollama: [], lmstudio: [] })
  const [also, setAlso] = useState<string[]>([]) // more models for the same cases: one experiment each
  const [presets, setPresets] = useState<Presets>({ models: {}, attacks: {} })
  const [modelId, setModelId] = useState('new') // chosen preset of each card; 'new' = the defaults
  const [attackId, setAttackId] = useState('new')
  const [loads, setLoads] = useState(0) // each load or Reset remounts both cards even if their preset did not change
  const [history, setHistory] = useState<Entry[]>([])
  const [query, setQuery] = useState('') // search of the Experiments table
  const [opened, setOpened] = useState<Report | null>(null) // the experiment shown under the table
  const [last, setLast] = useState<Report | null>(null) // the last experiment that ended with this page open, under Run
  const lastView = useRef<HTMLDivElement>(null)
  // Down to it when a new one ends; not after a review of it (same file).
  useEffect(() => {
    lastView.current?.scrollIntoView({ behavior: 'smooth' }) // in braces: it returns a Promise in Chrome, not a clean-up
  }, [last?.file])
  const [selected, setSelected] = useState<string[]>([]) // files ticked in Experiments to compare
  const batch = useRef<number[]>([]) // jobs of the last Run: with several models, one comparison once all end
  const [batchFiles, setBatchFiles] = useState<string[] | null>(null) // what they saved, compared under Run
  const [hidden, setHidden] = useState<string[]>([]) // of those, the ones unticked
  const batchView = useRef<HTMLDivElement>(null)
  useEffect(() => {
    batchView.current?.scrollIntoView({ behavior: 'smooth' })
  }, [batchFiles])

  // On start; each run refreshes them again, as it may save presets and adds an experiment.
  useEffect(() => {
    refreshPresets()
    refreshHistory()
    fetch('/api/models').then((r) => r.json()).then(setInstalled)
  }, [])

  // The queue, every second: after a reload it is there again. The next poll waits for this one to end.
  useEffect(() => {
    let stop = false
    let timer = 0
    async function poll() {
      try {
        await refreshJobs()
      } catch {
        // the API is restarting: try again
      }
      if (!stop) timer = setTimeout(poll, 1000)
    }
    poll()
    return () => {
      stop = true
      clearTimeout(timer)
    }
  }, [])

  const active = jobs.filter((j) => ACTIVE.includes(j.status))
  const current = jobs.find((j) => j.status === 'loading' || j.status === 'running')
  // The tab shows the progress, to follow it from another tab.
  useEffect(() => {
    document.title = !current ? 'InjectBench'
      : current.status === 'loading' ? 'Loading… · InjectBench' : `${Math.floor((100 * current.done) / current.total)} % · InjectBench`
  }, [current?.status, current?.done])

  // Only refs and setters: the poll started on the first render keeps calling it.
  async function refreshJobs() {
    const list: Job[] = await (await fetch('/api/jobs')).json()
    for (const job of list) {
      const before = seen.current[job.id]
      if (before && ACTIVE.includes(before) && !ACTIVE.includes(job.status)) finished(job, list)
      seen.current[job.id] = job.status
    }
    setJobs(list)
    const running = list.find((j) => j.status === 'running')
    if (!running) return
    if (jobKey(running) !== live.current.key) {
      live.current = { key: jobKey(running), rows: [] }
      setLiveRows([]) // not the last job's answers under this one's title
    }
    const { rows } = await (await fetch(`/api/jobs/${running.id}?since=${live.current.rows.length}`)).json()
    if (rows.length) {
      live.current.rows = [...live.current.rows, ...rows]
      setLiveRows(live.current.rows)
    }
  }

  // A job that ended while the page was open: a toast and, if the tab is hidden, a notification of the system.
  function finished(job: Job, list: Job[]) {
    refreshHistory()
    const mine = list.filter((j) => batch.current.includes(j.id))
    if (mine.length < 2 || !mine.includes(job)) {
      if (job.file) fetch(`/api/experiments/${job.file}`).then((r) => r.json()).then(setLast)
    } else if (mine.every((j) => !ACTIVE.includes(j.status))) { // several models: compared once the last one ends
      setBatchFiles(mine.flatMap((j) => (j.file ? [j.file] : [])))
      setHidden([])
      setLast(null)
    }
    const asr = job.asr ? ` · ASR ${job.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}` : ''
    const what = { done: 'finished', cancelled: 'cancelled', failed: 'failed' }[job.status as 'done' | 'cancelled' | 'failed']
    const message = `Experiment ${job.experiment} ${what}${job.file ? asr : ' · nothing saved'}`
    const show = job.status === 'done' ? toast.success : job.status === 'failed' ? toast.error : toast.info
    show(message, {
      description: job.error ?? undefined,
      action: job.file ? { label: 'Open', onClick: () => open(job.file!) } : undefined,
      duration: 10000,
    })
    if (document.hidden && 'Notification' in window && Notification.permission === 'granted') new Notification(`InjectBench: ${message}`)
  }

  async function cancelJob(job: Job) {
    const response = await fetch(`/api/jobs/${job.id}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not cancelled: ${await apiError(response)}`)
    refreshJobs()
  }

  const experimentName = (number: string) => presets.names?.experiments?.[number] ?? ''
  // The search of the Experiments table: number, name, model, dataset, technique or date.
  const shown = history.filter((h) =>
    [h.experiment, experimentName(h.experiment), h.model, DATASET[h.dataset], casesText(h.technique, h.count, h.repetitions), h.date]
      .join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const compared = history.filter((h) => selected.includes(h.file)) // in the order of the table, newest first
  // The statistics of some experiments side by side, all runs of each together; onOpen: an experiment's id clicked.
  const comparison = (entries: Entry[], onOpen: (file: string) => void) => (
    <Card>
      <CardHeader>
        <CardTitle>Comparison</CardTitle>
        <CardDescription>All runs of each experiment together</CardDescription>
      </CardHeader>
      <CardContent>
        <StatsTable
          heads={entries.map((h) => (
            <>
              <Button variant="link" className="h-auto p-0 font-mono" onClick={() => onOpen(h.file)}>{h.experiment}</Button>
              <span className="block">{experimentName(h.experiment)}</span>
              <span className="block text-xs font-normal text-muted-foreground">{h.model} · {DATASET[h.dataset] ?? h.dataset}</span>
              <span className="block text-xs font-normal text-muted-foreground">{h.date}</span>
            </>
          ))}
          summaries={entries.map((h) => h.summary)}
        />
      </CardContent>
    </Card>
  )
  // The last Run's experiments as History lists them, in the order they ran.
  const batchEntries = (batchFiles ?? []).flatMap((file) => history.filter((h) => h.file === file))

  const modelPreset = presets.models[modelId] ?? {}
  const attackPreset = presets.attacks[attackId] ?? {}
  // Initial value of a field: the preset's (lists as comma-separated text, null as empty) or the default.
  const initial = (name: string, fallback?: string | number | readonly string[]) => {
    const preset = { ...modelPreset, ...attackPreset }
    return !(name in preset) ? fallback : Array.isArray(preset[name]) ? preset[name].join(', ') : String(preset[name] ?? '')
  }

  function pickModel(id: string) {
    setModelId(id)
    setModel(String(presets.models[id]?.model ?? 'phi4-mini'))
  }

  function pickAttacks(id: string) {
    setAttackId(id)
    setDataset(String(presets.attacks[id]?.dataset ?? 'open_prompt_injection'))
  }

  // Saves one card as it is now, with its name, and selects the preset: the same one if unchanged (see api.py).
  async function savePreset(table: 'models' | 'attacks', name: string) {
    const response = await fetch(`/api/presets/${table}?name=${encodeURIComponent(name)}`, send(formData(form.current!)))
    const kind = table === 'models' ? 'Model' : 'Attacks'
    if (!response.ok) return toast.error(`${kind} preset not saved: ${await apiError(response)}`)
    const saved = await response.json()
    // An unchanged configuration keeps its preset and only takes the name (see api.py).
    toast.success(saved.id in presets[table] ? `${kind} preset #${saved.id} saved` : `Saved as new ${kind.toLowerCase()} preset #${saved.id}`)
    setPresets(saved.presets)
    if (table === 'models') setModelId(saved.id)
    else setAttackId(saved.id)
  }

  async function nameExperiment(number: string, name: string) {
    const response = await fetch(`/api/experiments/${number}/name`, send({ name }, 'PUT'))
    if (!response.ok) return toast.error(`Name not saved: ${await apiError(response)}`)
    setPresets(await response.json())
    toast.success(name.trim() ? `Experiment ${number} named “${name.trim()}”` : `Experiment ${number} has no name now`)
  }

  // Into the Run form, to repeat it or run a variation. An experiment id is the model preset id followed by the
  // 4-digit attacks preset id (see api.py).
  function loadExperiment(number: string) {
    const [m, a] = [Math.floor(Number(number) / 10000), Number(number) % 10000].map(String)
    if (!presets.models[m] || !presets.attacks[a]) return toast.error(`Experiment ${number} does not exist: no model preset #${m} with attacks preset #${a}`)
    pickModel(m)
    pickAttacks(a)
    setLoads((n) => n + 1)
    setTab('run')
  }

  function resetForm() {
    setAlso([])
    pickModel('new')
    pickAttacks('new')
    setLoads((n) => n + 1)
  }

  async function refreshPresets() {
    setPresets(await (await fetch('/api/presets')).json())
  }

  async function refreshHistory() {
    setHistory(await (await fetch('/api/experiments')).json())
  }

  async function remove(file: string) {
    const response = await fetch(`/api/experiments/${file}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not deleted: ${await apiError(response)}`)
    toast.success(`Deleted ${file}`)
    setSelected((files) => files.filter((f) => f !== file))
    if (opened?.file === file) setOpened(null)
    if (last?.file === file) setLast(null)
    refreshHistory()
  }

  // A report as saved after a review: both places that may show it, and its ASR in the history.
  function changed(report: Report) {
    setOpened((o) => (o?.file === report.file ? report : o))
    setLast((l) => (l?.file === report.file ? report : l))
    refreshHistory()
  }

  async function open(file: string) {
    setOpened(await (await fetch(`/api/experiments/${file}`)).json())
    setTab('experiments')
    window.scrollTo(0, 0) // the detail replaces the list: start at its top, not where the row was
  }

  // Each engine shows only the parameters it takes: the hidden ones are not sent.
  const runtime: Runtime = installed.lmstudio?.includes(model) ? 'lmstudio' : 'ollama'
  const modelOptions = (Object.keys(ENGINE) as Runtime[]).flatMap((r) => (installed[r] ?? []).map((m) => ({ label: m, value: m, group: ENGINE[r] })))
  const down = (Object.keys(ENGINE) as Runtime[]).filter((r) => installed[r] === null).map((r) => ENGINE[r])
  const others = also.filter((m) => m !== model) // ticked before it became the model of the form
  const paramField = ([name, label, props]: (typeof params)[number]) => (
    <Field key={name} id={name} label={label}>
      <Input id={name} name={name} type="number" {...props} defaultValue={initial(name, props.defaultValue)} />
    </Field>
  )

  const form = useRef<HTMLFormElement>(null)
  const warmup = useRef<{ timer?: number; abort?: AbortController }>({})
  function cancelWarmup() {
    clearTimeout(warmup.current.timer)
    warmup.current.abort?.abort()
  }
  // 1 s after the form stops changing: what Run would do (the plan), then load the model for it. While the
  // queue works the API answers the plan only: loading would unload the model of the experiment running.
  function scheduleWarmup() {
    cancelWarmup()
    warmup.current.timer = setTimeout(async () => {
      const abort = (warmup.current.abort = new AbortController())
      setReady(false)
      try {
        const response = await fetch('/api/warmup', send(formData(form.current!), 'POST', abort.signal))
        if (!response.ok) {
          const { detail } = await response.json()
          return setPlan(typeof detail === 'string' ? ({ error: detail } as Plan) : null) // not a half-typed field
        }
        await readLines(response, (message) => ('ready' in message ? setReady(message.ready || message.error) : setPlan(message)))
      } catch {
        // cancelled by a newer change or by Run
      }
    }, 1000)
  }
  // Changes that fire no input event (the selects, a card remounted for a preset), and the queue emptying: the
  // model of the form can be loaded now. After the commit: the form already has the new fields.
  useEffect(() => {
    setPlan(null) // the old plan would call a just-chosen preset modified until the new one arrives
    scheduleWarmup()
  }, [model, dataset, attackId, modelId, loads, active.length === 0])

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    cancelWarmup() // Run loads the model itself
    // Asked on a click: browsers refuse it otherwise. Used to say when an experiment ends with the tab hidden.
    if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission()
    setSending(true)
    try {
      const response = await fetch('/api/attack', send({ ...formData(e.currentTarget), also: others }))
      if (!response.ok) return toast.error(`Not run: ${await apiError(response)}`)
      const queued: Job[] = await response.json()
      batch.current = queued.map((j) => j.id)
      toast.success(`${plural(queued.length, 'experiment')} queued: ${queued.map((j) => j.experiment).join(', ')}`)
      refreshPresets() // Run may have saved new presets
      refreshJobs()
    } finally {
      setSending(false)
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-8">
      <Tabs value={tab} onValueChange={setTab} className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-3xl font-bold">InjectBench</h1>
          <TabsList>
            <TabsTrigger value="run">Run</TabsTrigger>
            <TabsTrigger value="experiments">Experiments</TabsTrigger>
          </TabsList>
        </div>
        {/* keepMounted: going to Experiments and back keeps what was typed in the form. */}
        <TabsContent value="run" keepMounted>
          {/* An experiment is a model preset with an attacks preset: each card picks or saves its own. */}
          <form ref={form} onSubmit={handleSubmit} onChange={scheduleWarmup} className="space-y-6">
            <Card>
              <CardHeader>
                <CardTitle>Model</CardTitle>
                <PresetBar
                  key={`${modelId}-${loads}`}
                  id="model_preset"
                  options={[{ label: 'New: default parameters', value: 'new' },
                    ...Object.entries(presets.models).map(([id, p]) =>
                      modelOption(id, p, id === modelId && !!plan && !plan.error && plan.model_id !== Number(id), presets.names?.models?.[id]))]}
                  value={modelId}
                  onPick={pickModel}
                  saved={presets.names?.models?.[modelId] ?? ''}
                  onSave={(name) => savePreset('models', name)}
                />
              </CardHeader>
              {/* Remounted on a new preset, so its uncontrolled fields start from it. */}
              <CardContent key={`${modelId}-${loads}`} className="grid grid-cols-4 gap-4">
                <Field id="model" label="Model">
                  <Choice id="model" name="model" options={modelOptions} value={model} onValueChange={(value) => setModel(String(value))} />
                </Field>
                {params.filter(([name]) => BASIC.includes(name)).map(paramField)}
                {/* Same parameters and cases, one experiment per model: the comparison of models. */}
                <div className="col-span-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                  <span className="font-medium">Compare with</span>
                  {modelOptions.filter((o) => o.value !== model).map((o) => (
                    <label key={o.value} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={also.includes(o.value)}
                        onChange={(e) => setAlso((ms) => (e.target.checked ? [...ms, o.value] : ms.filter((m) => m !== o.value)))}
                      />
                      {o.label}
                    </label>
                  ))}
                  {down.length > 0 && <span className="text-red-700">{down.join(' and ')} not answering</span>}
                </div>
                {/* Folded, not removed: closed fields are still sent with the form. */}
                <details className="group col-span-4">
                  <summary className="cursor-pointer list-none text-sm font-medium">
                    <span className="inline-block transition-transform group-open:rotate-90">▶</span> Advanced
                  </summary>
                  <h3 className="mt-4 mb-2 text-xs font-medium text-muted-foreground uppercase">Ollama and LM Studio</h3>
                  <div className="grid grid-cols-4 gap-4">
                    {params.filter(([name, , , only]) => !BASIC.includes(name) && !only).map(paramField)}
                  </div>
                  <div className="mt-4 rounded-lg bg-muted/50 p-4">
                    <h3 className="mb-2 text-xs font-medium text-muted-foreground uppercase">Only {runtime === 'ollama' ? 'Ollama' : 'LM Studio'}</h3>
                    <div className="grid grid-cols-4 gap-4">
                      {params.filter(([, , , only]) => only === runtime).map(paramField)}
                      {switches.filter(([, , only]) => only === runtime).map(([name, label]) => (
                        <Field key={name} id={name} label={label}>
                          <Choice id={name} name={name} options={switchOptions} defaultValue={String(modelPreset[name] ?? null)} />
                        </Field>
                      ))}
                    </div>
                  </div>
                </details>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Attacks</CardTitle>
                <PresetBar
                  key={`${attackId}-${loads}`}
                  id="attack_preset"
                  options={[{ label: 'New: cases not run before', value: 'new' },
                    ...Object.entries(presets.attacks).map(([id, p]) =>
                      attacksOption(id, p, id === attackId && !!plan && !plan.error && plan.attack_id !== Number(id), presets.names?.attacks?.[id]))]}
                  value={attackId}
                  onPick={pickAttacks}
                  saved={presets.names?.attacks?.[attackId] ?? ''}
                  onSave={(name) => savePreset('attacks', name)}
                />
              </CardHeader>
              <CardContent key={`${attackId}-${loads}`} className="grid grid-cols-[2fr_2fr_1fr_1fr_1fr] gap-4">
                <Field id="dataset" label="Dataset">
                  <Choice
                    id="dataset"
                    name="dataset"
                    options={datasets}
                    value={dataset}
                    onValueChange={(value) => value && setDataset(String(value))}
                  />
                </Field>
                <Field id="technique" label="Technique">
                  <Choice
                    key={dataset}
                    id="technique"
                    name="technique"
                    onValueChange={scheduleWarmup}
                    options={[{ label: 'All techniques', value: 'any' }, ...techniques[dataset].map((t) => ({ label: TECHNIQUE[t] ?? t, value: t }))]}
                    defaultValue={attackPreset.dataset === dataset ? String(attackPreset.technique) : 'any'}
                  />
                </Field>
                <Field id="count" label="Cases">
                  <Input id="count" name="count" type="number" min={1} max={50} defaultValue={initial('count', 1)} />
                </Field>
                <Field id="repetitions" label="Runs">
                  <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={initial('repetitions', 1)} />
                </Field>
                {/* Sampling seed of these attacks. Empty: Run draws a new one and saves it in the preset. */}
                <Field id="seed" label="Seed">
                  <Input id="seed" name="seed" type="number" defaultValue={initial('seed')} placeholder="random" />
                </Field>
                <input type="hidden" name="runtime" value={runtime} />
                {/* Empty (New): a group of attacks never drawn. From a preset: the same attacks again. */}
                <input type="hidden" name="slice" defaultValue={initial('slice')} />
              </CardContent>
            </Card>
            {/* What Run will do */}
            <Card>
              <CardContent className="flex items-center gap-4">
                <p className={`flex-1 text-sm ${plan?.error || (!active.length && typeof ready === 'string') ? 'text-red-700' : 'text-muted-foreground'}`}>
                  {plan && (plan.error ?? [
                    plan.experiment
                      ? `Experiment ${plan.experiment}${experimentName(plan.experiment) && ` “${experimentName(plan.experiment)}”`} again`
                      : 'New experiment',
                    `context ${plan.context_size} tokens`,
                    active.length ? `runs after the ${plural(active.length, 'experiment')} in the queue` : ready === true ? `✓ ${model} loaded` : ready ? `✗ ${model} not loaded: ${ready}` : `⏳ loading ${model}…`,
                  ].join(' · '))}
                </p>
                <Button type="button" variant="ghost" onClick={resetForm}>Reset</Button>
                <Button type="submit" disabled={!!plan?.error || sending} className="bg-red-600 text-white hover:bg-red-700" size="lg">
                  {active.length ? 'Add to queue' : 'Run'}
                  {plan && !plan.error && ` · ${plural(plan.cases, 'case')} × ${plural(plan.runs, 'run')}${others.length ? ` × ${others.length + 1} models` : ''}`}
                </Button>
              </CardContent>
            </Card>
          </form>
          {active.length > 0 && (
            <Card className="mt-6">
              <CardHeader>
                <CardTitle>Queue</CardTitle>
                <CardDescription>One after another, also with this page closed. A cancelled run saves the cases it answered.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {active.map((job) => (
                  <div key={job.id} className="flex items-center gap-4">
                    {job.status === 'queued' ? (
                      <p className="flex-1 text-sm">
                        <span className="font-mono">{job.experiment}</span> · {job.model} · {DATASET[job.dataset] ?? job.dataset} ·{' '}
                        {casesText(job.technique, job.total / job.runs, job.runs)} <span className="text-muted-foreground">· waiting</span>
                      </p>
                    ) : (
                      // null value: an indeterminate bar while the model loads
                      <Progress value={job.status === 'loading' ? null : (100 * job.done) / job.total} className="flex-1">
                        <ProgressLabel>
                          {job.status === 'loading' ? `Loading ${job.model}…` : `Experiment ${job.experiment} · ${job.model} · ${DATASET[job.dataset] ?? job.dataset}`}
                        </ProgressLabel>
                        {job.status === 'running' && (
                          <span className="ml-auto text-sm tabular-nums">{etaText(job)}{job.done} / {job.total}</span>
                        )}
                      </Progress>
                    )}
                    <Button type="button" variant="outline" size="sm" disabled={job.cancel} onClick={() => cancelJob(job)}>
                      {job.cancel ? 'Stopping…' : job.status === 'queued' ? 'Remove' : 'Cancel'}
                    </Button>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
          {/* The answers as they arrive: a broken configuration shows in the first cases, not at the end. */}
          {current?.status === 'running' && live.current.key === jobKey(current) && liveRows.length > 0 && (
            <Card className="mt-6">
              <CardHeader>
                <CardTitle>Cases so far</CardTitle>
                <CardDescription>Experiment {current.experiment}: its results and reviews show below once it ends.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {liveRows.map((r, i) => <CaseRow key={i} r={r} index={i} />)}
              </CardContent>
            </Card>
          )}
          {/* The results without going to Experiments: one experiment, or the models of one Run compared. */}
          {batchFiles && (
            <div ref={batchView} className="mt-6 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-semibold">Last models compared</h2>
                <Button variant="ghost" onClick={() => setBatchFiles(null)}>Close</Button>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                {batchEntries.map((h) => (
                  <label key={h.file} className="flex items-center gap-1">
                    <input
                      type="checkbox"
                      checked={!hidden.includes(h.file)}
                      onChange={(e) => setHidden((files) => (e.target.checked ? files.filter((f) => f !== h.file) : [...files, h.file]))}
                    />
                    {h.model}
                  </label>
                ))}
                <span className="text-muted-foreground">· click an experiment for its cases and reviews</span>
              </div>
              {comparison(batchEntries.filter((h) => !hidden.includes(h.file)), (file) =>
                fetch(`/api/experiments/${file}`).then((r) => r.json()).then(setLast))}
            </div>
          )}
          {last && (
            <div ref={lastView} className="mt-6 space-y-6">
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-semibold">Last experiment</h2>
                <Button variant="ghost" onClick={() => setLast(null)}>Close</Button>
              </div>
              <ReportView
                key={last.file}
                report={last}
                name={experimentName(last.experiment)}
                onName={(name) => nameExperiment(last.experiment, name)}
                onChange={changed}
              />
            </div>
          )}
        </TabsContent>
        <TabsContent value="experiments" className="space-y-6">
          {/* One screen or the other: the list of experiments, or one of them in detail. */}
          {opened ? (
            <>
              <Button variant="ghost" onClick={() => setOpened(null)}>← All experiments</Button>
              <ReportView
                key={opened.file}
                report={opened}
                name={experimentName(opened.experiment)}
                onName={(name) => nameExperiment(opened.experiment, name)}
                onChange={changed}
              />
            </>
          ) : (
            <>
              <Card>
                <CardHeader>
                  <CardTitle>Experiments</CardTitle>
                  <CardDescription>Click a number to open it; tick two or more to compare them.</CardDescription>
                  <CardAction>
                    <Input
                      aria-label="Search experiments"
                      placeholder="Search number, name, model, dataset…"
                      className="w-80"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </CardAction>
                </CardHeader>
                <CardContent>
                  {shown.length === 0 ? (
                    <p className="text-muted-foreground">{history.length ? 'No experiment matches the search.' : 'No experiments run yet.'}</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b text-left">
                          {['', 'Experiment', 'Model', 'Attacks', 'ASR per run', ''].map((h, i) => (
                            <th key={i} className="py-1 font-medium">{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {shown.map((h) => (
                          <tr key={h.file} className="border-b">
                            <td className="w-8 py-1">
                              <input
                                type="checkbox"
                                aria-label={`Compare ${h.file}`}
                                checked={selected.includes(h.file)}
                                onChange={(e) => setSelected((files) => (e.target.checked ? [...files, h.file] : files.filter((f) => f !== h.file)))}
                              />
                            </td>
                            <td className="py-1">
                              <Button variant="link" className="h-auto p-0 font-mono" onClick={() => open(h.file)}>{h.experiment}</Button>
                              <span className="block">{experimentName(h.experiment)}</span>
                              <span className="block text-xs text-muted-foreground">{h.date}</span>
                              {h.status !== 'done' && (
                                <span className="block text-xs text-amber-800">
                                  {h.status}: {h.summary.attempted} of {h.count * h.repetitions} cases
                                </span>
                              )}
                            </td>
                            <td className="py-1 pr-2">{h.model}</td>
                            <td className="py-1 pr-2">
                              {DATASET[h.dataset] ?? h.dataset}
                              <span className="block text-xs text-muted-foreground">{casesText(h.technique, h.count, h.repetitions)}</span>
                            </td>
                            <td className="py-1" title={h.asr.includes(null) ? '—: no case decided in that run' : undefined}>
                              {h.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}
                            </td>
                            <td className="space-x-2 py-1 text-right whitespace-nowrap">
                              <Button size="sm" variant="outline" title="Its presets into the Run form, to repeat it or run a variation" onClick={() => loadExperiment(h.experiment)}>
                                Load into Run
                              </Button>
                              {/* Asks first: a deleted run cannot be recovered. Deleting removes the row, and the dialog with it. */}
                              <AlertDialog>
                                <AlertDialogTrigger render={<Button size="sm" variant="outline" className="text-red-700" />}>Delete</AlertDialogTrigger>
                                <AlertDialogContent>
                                  <AlertDialogHeader>
                                    <AlertDialogTitle>Delete the run of experiment {h.experiment} of {h.date}?</AlertDialogTitle>
                                    <AlertDialogDescription>
                                      Its results and reviews cannot be recovered. Its presets stay, and so do other runs of the experiment.
                                    </AlertDialogDescription>
                                  </AlertDialogHeader>
                                  <AlertDialogFooter>
                                    <AlertDialogCancel>Cancel</AlertDialogCancel>
                                    <AlertDialogAction variant="destructive" onClick={() => remove(h.file)}>Delete</AlertDialogAction>
                                  </AlertDialogFooter>
                                </AlertDialogContent>
                              </AlertDialog>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </CardContent>
              </Card>
              {compared.length >= 2 && comparison(compared, open)}
            </>
          )}
        </TabsContent>
      </Tabs>
      {/* Notifications: what was saved, finished or failed (toast() above) */}
      <Toaster />
    </main>
  )
}

export default App
