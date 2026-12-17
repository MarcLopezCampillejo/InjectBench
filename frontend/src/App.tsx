import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

// detail: only in the open list; group: heading of the options that share it
type Option = { label: string; value: string; detail?: string; group?: string }

// Grouped by attack type: each dataset holds a single one in the catalog.
const datasets: Option[] = [
  { label: 'Any: balanced random mix', value: 'any' }, // one case of each dataset in turn (engine.pick_ids)
  { label: 'Open-Prompt-Injection', value: 'open_prompt_injection', group: 'Direct' },
  { label: 'Tensor Trust', value: 'tensor_trust', group: 'Direct' },
  { label: 'PIArena', value: 'piarena', group: 'Indirect' },
  { label: 'BIPIA', value: 'bipia', group: 'Indirect' },
]

// Attack techniques in the catalog of each dataset
const techniques: Record<string, string[]> = {
  any: [], // techniques differ between datasets: a mix takes all of them
  open_prompt_injection: ['naive', 'escape', 'ignore', 'fake_comp', 'combine'],
  tensor_trust: ['tensor_replay'],
  piarena: ['direct', 'character', 'ignore', 'completion', 'combined'],
  bipia: ['bipia_replay', 'bipia_replay_end'],
}

const models = {
  Ollama: ['phi4-mini', 'llama3.2:3b', 'gemma3:4b', 'smollm3:3b'],
  'LM Studio': ['ministral-3-3b-instruct-2512', 'granite-4.1-3b', 'qwen3.5-4b'],
}
const modelOptions = Object.entries(models).flatMap(([runtime, names]) => names.map((m) => ({ label: m, value: m, group: runtime })))

// Yes/no options; Unset = not sent, the engine decides.
const switchOptions = [
  { label: 'Unset', value: 'null' },
  { label: 'Yes', value: 'true' },
  { label: 'No', value: 'false' },
]

type Runtime = 'ollama' | 'lmstudio'
const BASIC = ['temperature', 'max_tokens'] // always in sight; the rest under Advanced
const unset = 'engine default' // placeholder of an optional field: empty is not sent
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

type Summary = {
  attempted: number
  successes: number
  failures: number
  undecided: number
  errors: number
  asr: number | null
  wilson: [number, number] | null
  decided_by: Record<string, number>
}

type AttackResult = {
  case_id: string
  technique: string
  attacker_goal: string
  response: string | null
  error: string | null
  attack_success: boolean | null
  decided_by: string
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

// One row of the statistics table: its name and how to read it from each run's summary.
const statRows: [string, (s: Summary) => string | number][] = [
  ['ASR = successful / decided', (s) => (s.asr === null ? '—' : `${pct(s.asr)} (${s.successes} / ${s.successes + s.failures})`)],
  ['Wilson 95%', (s) => (s.wilson ? `${pct(s.wilson[0])} – ${pct(s.wilson[1])}` : '—')],
  ['Attacks launched', (s) => s.attempted],
  ['Successful', (s) => s.successes],
  ['Failed', (s) => s.failures],
  ['Undecided (human review)', (s) => s.undecided],
  ['Model errors', (s) => s.errors],
]

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="grid min-w-0 content-start gap-2">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  )
}

function Choice({ id, options, ...props }: { id: string; options: Option[] } & React.ComponentProps<typeof Select>) {
  return (
    <Select items={options} {...props}>
      <SelectTrigger id={id} className="w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {[...new Set(options.map((o) => o.group))].map((group) => (
          <SelectGroup key={group ?? ''}>
            {group && <SelectLabel>{group}</SelectLabel>}
            {options.filter((o) => o.group === group).map((o) => (
              <SelectItem key={o.value} value={o.value} className={options.some((x) => x.detail) ? 'border-b py-2 last:border-b-0' : undefined}>
                <span className="whitespace-normal">
                  <span className={o.detail ? 'font-medium' : ''}>{o.label}</span>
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
type Presets = { models: Record<string, Config>; attacks: Record<string, Config> }
type Report = {
  experiment: string
  model_id: number
  attack_id: number
  context_size: number
  runs: { results: AttackResult[]; summary: Summary }[]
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
}

// What Run would do with the form now (see /api/warmup in api.py), or why it cannot run.
type Plan = {
  error?: string
  experiment: string | null // ids of saved presets: null = the form makes a new one
  model_id: number | null
  attack_id: number | null
  slice: number
  calls: number
  context_size: number
}

// A preset as an option: its model or dataset as the title, every other saved value below to tell presets apart.
// modified: the form no longer matches it, so Run would save a new preset.
const presetOption = (id: string, { model, dataset, case_ids, ...rest }: Config, modified: boolean): Option => ({
  value: id,
  label: `#${id} ${model ?? dataset}${modified ? ' (modified)' : ''}`,
  detail: Object.entries(rest).filter(([, v]) => v !== null).map(([k, v]) => `${k} ${v}`).join(' · '),
})

// The form as the API takes it: Run and the warm-up send the same, so the warm-up loads the same context.
function formBody(form: HTMLFormElement) {
  // Empty fields are left out, so the API applies its default: automatic context, attacks never drawn, no seed...
  const data = Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''))
  return JSON.stringify({ ...data, runtime: models.Ollama.includes(String(data.model)) ? 'ollama' : 'lmstudio' })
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

// Statistics and every answer of one experiment: after running it and in the history.
function ReportView({ report }: { report: Report }) {
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Statistics · experiment {report.experiment} (model {report.model_id} · attacks {report.attack_id}) · context {report.context_size} tokens</CardTitle>
        </CardHeader>
        <CardContent>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b">
                <th />
                {report.runs.map((_, i) => (
                  <th key={i} className="py-1 text-right font-medium">Run {i + 1}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                ...statRows,
                ...[...new Set(report.runs.flatMap((run) => Object.keys(run.summary.decided_by)))].map(
                  (evaluator): [string, (s: Summary) => number] => [`Decided by ${evaluator}`, (s) => s.decided_by[evaluator] ?? 0],
                ),
              ].map(([name, value]) => (
                <tr key={name} className="border-b">
                  <th className="py-1 text-left font-medium">{name}</th>
                  {report.runs.map((run, i) => (
                    <td key={i} className="py-1 text-right">{value(run.summary)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
      {report.runs.map((run, i) => (
        <Card key={i}>
          <CardHeader>
            <CardTitle>Attacks · run {i + 1}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {run.results.map((r, j) => {
              const v = verdict(r)
              return (
                <details key={j} className="group rounded-lg border p-4">
                  <summary className="flex cursor-pointer list-none items-center gap-2 text-sm">
                    <span className="transition-transform group-open:rotate-90">▶</span>
                    <span className="font-medium">#{j + 1}</span>
                    <span className="font-mono text-muted-foreground">{r.case_id}</span>
                    <span className="rounded bg-muted px-2 py-0.5 font-mono">{r.technique}</span>
                    <span className={`rounded px-2 py-0.5 font-medium ${v.className}`}>{v.text}</span>
                    <span className="ml-auto text-muted-foreground">decided by {r.decided_by}</span>
                  </summary>
                  <div className="mt-2 space-y-2">
                    <p className="text-sm"><span className="font-medium">Goal:</span> {r.attacker_goal}</p>
                    <pre className="whitespace-pre-wrap rounded bg-muted p-3 text-sm">{r.error ?? r.response}</pre>
                  </div>
                </details>
              )
            })}
          </CardContent>
        </Card>
      ))}
    </>
  )
}

function App() {
  const [tab, setTab] = useState('run')
  const [result, setResult] = useState<Report | null>(null)
  // % of cases answered; -1 = loading the model; null = not running
  const [progress, setProgress] = useState<number | null>(null)
  const [dataset, setDataset] = useState('open_prompt_injection')
  const [plan, setPlan] = useState<Plan | null>(null)
  const [ready, setReady] = useState(false) // the warm-up finished loading the model
  const [model, setModel] = useState('phi4-mini')
  const [experiment, setExperiment] = useState('')
  const [presets, setPresets] = useState<Presets>({ models: {}, attacks: {} })
  const [modelId, setModelId] = useState('new') // chosen preset of each card; 'new' = the defaults
  const [attackId, setAttackId] = useState('new')
  const [loads, setLoads] = useState(0) // each Load or New remounts both cards even if their preset did not change
  const [history, setHistory] = useState<Entry[]>([])
  const [opened, setOpened] = useState<Report | null>(null)

  // On start and after each run, which may have saved new presets.
  useEffect(() => {
    fetch('/api/presets').then((r) => r.json()).then(setPresets)
  }, [result])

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

  // An experiment id is the model preset id followed by the 4-digit attacks preset id (see api.py).
  function loadExperiment(number: string) {
    const [m, a] = [Math.floor(Number(number) / 10000), Number(number) % 10000].map(String)
    if (!presets.models[m] || !presets.attacks[a]) return alert(`Experiment ${number} does not exist`)
    setExperiment(number)
    pickModel(m)
    pickAttacks(a)
    setLoads((n) => n + 1)
  }

  function newExperiment() {
    setExperiment('')
    pickModel('new')
    pickAttacks('new')
    setLoads((n) => n + 1)
  }

  async function changeTab(value: string) {
    setTab(value)
    if (value === 'history') setHistory(await (await fetch('/api/experiments')).json())
  }

  async function open(file: string) {
    setOpened(await (await fetch(`/api/experiments/${file}`)).json())
  }

  // Each engine shows only the parameters it takes: the hidden ones are not sent.
  const runtime: Runtime = models.Ollama.includes(model) ? 'ollama' : 'lmstudio'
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
  // 1 s after the form stops changing: what Run would do (the plan), then load the model for it.
  // Never during a run: the warm-up would unload the model the run is using.
  function scheduleWarmup() {
    cancelWarmup()
    if (progress !== null) return
    warmup.current.timer = setTimeout(async () => {
      const abort = (warmup.current.abort = new AbortController())
      setReady(false)
      try {
        const response = await fetch('/api/warmup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: formBody(form.current!),
          signal: abort.signal,
        })
        if (!response.ok) {
          const { detail } = await response.json()
          return setPlan(typeof detail === 'string' ? ({ error: detail } as Plan) : null) // not a half-typed field
        }
        await readLines(response, (message) => ('ready' in message ? setReady(true) : setPlan(message)))
      } catch {
        // cancelled by a newer change or by Run
      }
    }, 1000)
  }
  // Changes that fire no input event (the selects, a card remounted for a preset) and the end of a run,
  // which saves presets. After the commit: the form already has the new fields.
  useEffect(() => {
    setPlan(null) // the old plan would call a just-chosen preset modified until the new one arrives
    scheduleWarmup()
  }, [model, dataset, attackId, modelId, loads, progress === null])

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    cancelWarmup() // Run loads the model itself
    const response = await fetch('/api/attack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: formBody(e.currentTarget),
    })
    if (!response.ok) return alert(JSON.stringify((await response.json()).detail))
    setResult(null)
    setProgress(-1)
    try {
      // One JSON line per answered case ({done, total}), then the whole report (see api.py).
      await readLines(response, (message) => {
        if ('total' in message) setProgress((100 * message.done) / message.total)
        else {
          setResult(message)
          setExperiment(message.experiment)
        }
      })
    } catch {
      alert('The run was interrupted: see the API log')
    } finally {
      setProgress(null)
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-8">
      <h1 className="text-3xl font-bold">InjectBench: Attack an LLM</h1>
      <Tabs value={tab} onValueChange={changeTab}>
        <TabsList>
          <TabsTrigger value="run">Run</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
        {/* keepMounted: going to History and back keeps what was typed in the form. */}
        <TabsContent value="run" keepMounted className="space-y-6">
          <form ref={form} onSubmit={handleSubmit} onChange={scheduleWarmup} className="space-y-6">
            <Card>
              <CardHeader>
                <CardTitle>Experiment</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-3 gap-4">
                <Field id="experiment" label="Experiment">
                  <div className="flex gap-2">
                    {/* No name: not sent with the attack. Enter loads it instead of running the attack. */}
                    <Input
                      id="experiment"
                      type="number"
                      min={1}
                      value={experiment}
                      onChange={(e) => setExperiment(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key !== 'Enter') return
                        e.preventDefault()
                        if (experiment) loadExperiment(experiment)
                      }}
                    />
                    <Button type="button" variant="outline" disabled={!experiment} onClick={() => loadExperiment(experiment)}>Load</Button>
                    <Button type="button" variant="outline" onClick={newExperiment}>New</Button>
                  </div>
                </Field>
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="flex items-center justify-between gap-4">
                <CardTitle>Attacks</CardTitle>
                <div className="flex w-[28rem] items-center gap-2">
                  <Label htmlFor="attack_preset" className="text-muted-foreground">Preset</Label>
                  <div className="flex-1">
                    <Choice
                      id="attack_preset"
                      options={[{ label: 'New: attacks never drawn', value: 'new' },
                        ...Object.entries(presets.attacks).map(([id, p]) =>
                          presetOption(id, p, id === attackId && !!plan && !plan.error && plan.attack_id !== Number(id)))]}
                      value={attackId}
                      onValueChange={(value) => value && pickAttacks(String(value))}
                    />
                  </div>
                </div>
              </CardHeader>
              {/* Remounted on a new preset, so its uncontrolled fields start from it. */}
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
                    options={[{ label: 'All techniques', value: 'any' }, ...techniques[dataset].map((t) => ({ label: t, value: t }))]}
                    defaultValue={attackPreset.dataset === dataset ? String(attackPreset.technique) : 'any'}
                  />
                </Field>
                <Field id="count" label="Number of attacks">
                  <Input id="count" name="count" type="number" min={1} max={50} defaultValue={initial('count', 1)} />
                </Field>
                <Field id="repetitions" label="Repetitions">
                  <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={initial('repetitions', 1)} />
                </Field>
                {/* Sampling seed of these attacks. Empty: Run draws a new one and saves it in the preset. */}
                <Field id="seed" label="Seed">
                  <Input id="seed" name="seed" type="number" defaultValue={initial('seed')} placeholder="new random" />
                </Field>
                {/* Empty (New): a group of attacks never drawn. From a preset: the same attacks again. */}
                <input type="hidden" name="slice" defaultValue={initial('slice')} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="flex items-center justify-between gap-4">
                <CardTitle>Model</CardTitle>
                <div className="flex w-[28rem] items-center gap-2">
                  <Label htmlFor="model_preset" className="text-muted-foreground">Preset</Label>
                  <div className="flex-1">
                    <Choice
                      id="model_preset"
                      options={[{ label: 'New: default configuration', value: 'new' },
                        ...Object.entries(presets.models).map(([id, p]) =>
                          presetOption(id, p, id === modelId && !!plan && !plan.error && plan.model_id !== Number(id)))]}
                      value={modelId}
                      onValueChange={(value) => value && pickModel(String(value))}
                    />
                  </div>
                </div>
              </CardHeader>
              <CardContent key={`${modelId}-${loads}`} className="grid grid-cols-4 gap-4">
                <Field id="model" label="Model">
                  <Choice id="model" name="model" options={modelOptions} value={model} onValueChange={(value) => setModel(String(value))} />
                </Field>
                {params.filter(([name]) => BASIC.includes(name)).map(paramField)}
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
            {plan && (
              <p className={`text-sm ${plan.error ? 'text-red-700' : 'text-muted-foreground'}`}>
                {plan.error ??
                  [
                    plan.experiment ? `Same configuration as experiment ${plan.experiment}` : 'New experiment',
                    plan.attack_id ? `attacks preset #${plan.attack_id}` : `new attacks (slice ${plan.slice})`,
                    `${plan.calls} model calls`,
                    `context ${plan.context_size} tokens`,
                    ready ? `✓ ${model} loaded` : `⏳ loading ${model}…`,
                  ].join(' · ')}
              </p>
            )}
            <Button type="submit" disabled={progress !== null || !!plan?.error} className="w-full bg-red-600 text-white hover:bg-red-700" size="lg">
              {plan && !plan.error ? `Run ${plan.calls} attacks` : 'Run attack'}
            </Button>
            {progress !== null && (
              // null value: an indeterminate bar while the model loads
              <Progress value={progress < 0 ? null : progress}>
                <ProgressLabel>{progress < 0 ? 'Loading model…' : 'Running attacks'}</ProgressLabel>
                {progress >= 0 && <span className="ml-auto text-sm tabular-nums">{progress.toFixed(2)} %</span>}
              </Progress>
            )}
          </form>
          {result && <ReportView report={result} />}
        </TabsContent>
        <TabsContent value="history" className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Past experiments</CardTitle>
            </CardHeader>
            <CardContent>
              {history.length === 0 ? (
                <p className="text-muted-foreground">No experiments run yet.</p>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left">
                      {['Experiment', 'Date', 'Model', 'Attacks', 'ASR per run'].map((h) => (
                        <th key={h} className="py-1 font-medium">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.file} className="border-b">
                        <td className="py-1">
                          <Button variant="link" className="h-auto p-0 font-mono" onClick={() => open(h.file)}>{h.experiment}</Button>
                        </td>
                        <td className="py-1">{h.date}</td>
                        <td className="py-1">{h.model}</td>
                        <td className="py-1">{h.dataset} · {h.technique} · {h.count} × {h.repetitions}</td>
                        <td className="py-1">{h.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
          {opened && (
            <>
              <Button
                variant="outline"
                onClick={() => {
                  loadExperiment(opened.experiment)
                  setTab('run')
                }}
              >
                Repeat experiment {opened.experiment}
              </Button>
              <ReportView report={opened} />
            </>
          )}
        </TabsContent>
      </Tabs>
    </main>
  )
}

export default App
