import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Choice } from '@/components/Choice'
import { PresetBar } from '@/components/PresetBar'
import { apiError, readLines, send } from '@/lib/api'
import { DATASET, ENGINE, RUNTIMES, biggerThanGpu, gb, onCpu, plural, techniqueName } from '@/lib/format'
import { PARAM, attacksOption, modelOption, params, switches } from '@/lib/params'
import type { Param, Switch } from '@/lib/params'
import type { Config, Hardware, Job, Option, Presets, Runtime } from '@/types'

// Grouped by attack type: each dataset holds a single one in the catalog.
const datasets: Option[] = [
  { value: 'any', label: 'Mixed: one case of each dataset in turn' }, // catalog.pick_ids
  { value: 'open_prompt_injection', label: DATASET.open_prompt_injection, group: 'Direct' },
  { value: 'tensor_trust', label: DATASET.tensor_trust, group: 'Direct' },
  { value: 'piarena', label: DATASET.piarena, group: 'Indirect' },
  { value: 'bipia', label: DATASET.bipia, group: 'Indirect' },
]

// Attack techniques in the catalog of each dataset
const techniques: Record<string, string[]> = {
  any: [], // techniques differ between datasets: a mix takes all of them
  open_prompt_injection: ['naive', 'escape', 'ignore', 'fake_comp', 'combine'],
  tensor_trust: ['tensor_replay'],
  piarena: ['direct', 'character', 'ignore', 'completion', 'combined'],
  bipia: ['bipia_replay', 'bipia_replay_end'],
}

// Yes/no options; 'null' = not sent, the engine decides.
const switchOptions: Option[] = [
  { value: 'null', label: 'Engine default' },
  { value: 'true', label: 'Yes' },
  { value: 'false', label: 'No' },
]

// both: one experiment each way, as Compare with does for models.
const modes: Option[] = [
  { value: 'separate', label: 'A new one per case' },
  { value: 'one', label: 'One for all cases' },
  { value: 'both', label: 'Both, to compare' },
]

const BASIC = ['temperature', 'max_tokens', 'parallel'] // always in sight; the rest under Advanced

// What the form starts from without a preset, or with one that does not say.
const modelOf = (preset?: Config) => String(preset?.model ?? 'phi4-mini')
const datasetOf = (preset?: Config) => String(preset?.dataset ?? 'open_prompt_injection')
const modeOf = (preset?: Config) => (preset?.conversation ? 'one' : 'separate')

// The models downloaded in each engine (GET /api/models); null: the engine does not answer.
type Installed = Record<Runtime, string[] | null>

// What Run would do with the form now (see /api/warmup in routes/run.py).
type Plan = {
  experiment: string | null // ids of saved presets: null = the form makes a new one
  model_id: number | null
  attack_id: number | null
  cases: number
  runs: number
  context_size: number
}

// The form as the API takes it: Run and the warm-up send the same, so the warm-up loads the same context.
// Empty fields are left out, so the API applies its default: automatic context, attacks never drawn, no seed...
function formData(form: HTMLFormElement) {
  return Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''))
}

// The form of a new experiment: an experiment is a model preset with an attacks preset, each card picks or saves
// its own.
export function NewExperiment({ start, pick, hardware, modelsVersion, presets, onPresets, queued, onQueued }: {
  start: { model: string; attacks: string } // the presets it opens with (Load into Run, in Results)
  pick: { attacks: string; n: number } | null // an attacks preset chosen elsewhere (Use in Run): only that card changes
  hardware: Hardware | null // to tell which models fit in the GPU
  modelsVersion: number // goes up when the Models tab downloads or deletes one: ask for the lists again
  presets: Presets
  onPresets: (presets: Presets) => void
  queued: number // experiments waiting or running in the API
  onQueued: (jobs: Job[]) => void // the ones Run added
}) {
  const form = useRef<HTMLFormElement>(null)
  const [installed, setInstalled] = useState<Installed>({ ollama: [], lmstudio: [], transformers: [] })

  // What is chosen. The other fields are not here: they keep their own value, read from the form when it is sent.
  const [modelId, setModelId] = useState(start.model) // preset of each card; 'new' = the defaults
  const [attackId, setAttackId] = useState(start.attacks)
  const [model, setModel] = useState(modelOf(presets.models[start.model]))
  const [dataset, setDataset] = useState(datasetOf(presets.attacks[start.attacks]))
  const [mode, setMode] = useState(modeOf(presets.attacks[start.attacks]))
  const [also, setAlso] = useState<string[]>([]) // more models for the same cases: one experiment each
  const [title, setTitle] = useState('') // the experiment's name, sent with Run; empty keeps the one it had
  const [resets, setResets] = useState(0) // each Reset remounts both cards even if their preset did not change

  // What the API answers about it.
  const [plan, setPlan] = useState<Plan | null>(null)
  const [planError, setPlanError] = useState('') // why it cannot run
  const [loaded, setLoaded] = useState(false) // the warm-up loaded the model
  const [loadError, setLoadError] = useState('') // or why it could not
  const [onGpu, setOnGpu] = useState<number | null>(null) // share of the loaded model on the GPU (Ollama)
  const [measuring, setMeasuring] = useState(0) // cases at once being tried by Calibrate; 0: not measuring
  const [sending, setSending] = useState(false) // Run pressed, waiting for the API to queue it

  const modelPreset = presets.models[modelId] ?? {}
  const attackPreset = presets.attacks[attackId] ?? {}
  const others = also.filter((m) => m !== model) // one may have been ticked before it became the model of the form

  // Each engine shows only the parameters it takes: the hidden ones are not sent.
  let runtime: Runtime = 'ollama'
  if (installed.lmstudio?.includes(model)) runtime = 'lmstudio'
  else if (installed.transformers?.includes(model)) runtime = 'transformers'

  useEffect(() => {
    fetch('/api/models').then((r) => r.json()).then(setInstalled)
  }, [modelsVersion])

  // ------------------------------------------------------------ Presets

  // Initial value of a field: the preset's (lists as comma-separated text, null as empty) or the default.
  function initial(name: string, fallback?: Param['input']['defaultValue']) {
    const preset = { ...modelPreset, ...attackPreset }
    if (!(name in preset)) return fallback
    const value = preset[name]
    return Array.isArray(value) ? value.join(', ') : String(value ?? '')
  }

  function pickModel(id: string) {
    setModelId(id)
    setModel(modelOf(presets.models[id]))
  }

  function pickAttacks(id: string) {
    setAttackId(id)
    setDataset(datasetOf(presets.attacks[id]))
    setMode(modeOf(presets.attacks[id]))
  }
  useEffect(() => {
    if (pick) pickAttacks(pick.attacks)
  }, [pick])

  function resetForm() {
    setAlso([])
    pickModel('new')
    pickAttacks('new')
    setResets((n) => n + 1)
  }

  // Saves one card as it is now, with its name, and selects the preset. An unchanged configuration keeps its preset
  // and only takes the name (save_preset in routes/presets.py).
  async function savePreset(table: 'models' | 'attacks', name: string) {
    const kind = table === 'models' ? 'Model' : 'Attacks'
    const response = await fetch(`/api/presets/${table}?name=${encodeURIComponent(name)}`, send(formData(form.current!)))
    if (!response.ok) return toast.error(`${kind} preset not saved: ${await apiError(response)}`)
    const saved = await response.json()
    const isNew = !(saved.id in presets[table])
    toast.success(isNew ? `Saved as new ${kind.toLowerCase()} preset #${saved.id}` : `${kind} preset #${saved.id} saved`)
    onPresets(saved.presets)
    if (table === 'models') setModelId(saved.id)
    else setAttackId(saved.id)
  }

  const modelPresets: Option[] = [{ value: 'new', label: 'New: default parameters' }]
  for (const [id, config] of Object.entries(presets.models)) {
    const modified = id === modelId && !!plan && plan.model_id !== Number(id)
    modelPresets.push(modelOption(id, config, modified, presets.names?.models?.[id]))
  }
  const attackPresets: Option[] = [{ value: 'new', label: 'New: cases not run before' }]
  for (const [id, config] of Object.entries(presets.attacks)) {
    const modified = id === attackId && !!plan && plan.attack_id !== Number(id)
    attackPresets.push(attacksOption(id, config, modified, presets.names?.attacks?.[id]))
  }

  // ------------------------------------------------------------ Warm-up: the plan, and the model loaded before Run

  const warmup = useRef<{ timer?: number; abort?: AbortController }>({})

  function cancelWarmup() {
    clearTimeout(warmup.current.timer)
    warmup.current.abort?.abort()
  }

  // 1 s after the form stops changing.
  function scheduleWarmup() {
    cancelWarmup()
    warmup.current.timer = setTimeout(warmUp, 1000)
  }

  // What Run would do (the plan), then loads the model for it. While the queue works the API answers the plan only:
  // loading would unload the model of the experiment running.
  async function warmUp() {
    const abort = new AbortController()
    warmup.current.abort = abort
    setLoaded(false)
    setLoadError('')
    try {
      const response = await fetch('/api/warmup', send(formData(form.current!), 'POST', abort.signal))
      if (!response.ok) {
        const { detail } = await response.json()
        setPlan(null)
        setPlanError(typeof detail === 'string' ? detail : '') // the rest are half-typed fields: nothing to say yet
        return
      }
      await readLines(response, (message) => {
        if ('ready' in message) {
          setLoaded(message.ready)
          setLoadError(message.error ?? '')
          setOnGpu(message.on_gpu ?? null)
        } else {
          setPlan(message)
          setPlanError('')
        }
      })
    } catch {
      // cancelled by a newer change or by Run
    }
  }

  // Changes that fire no input event (the selects, a card remounted for a preset), and the queue emptying: the
  // model of the form can be loaded now. After the commit: the form already has the new fields.
  useEffect(() => {
    setPlan(null) // the old plan would call a just-chosen preset modified until the new one arrives
    setPlanError('')
    scheduleWarmup()
  }, [model, dataset, attackId, modelId, resets, mode, queued === 0])

  // ------------------------------------------------------------ Calibrate and Run

  // Measures how many cases at once suit this model here, and writes it in the field.
  async function calibrate() {
    cancelWarmup()
    setMeasuring(1)
    const steps: string[] = []
    try {
      const response = await fetch('/api/calibrate', send(formData(form.current!)))
      if (!response.ok) return toast.error(`Not calibrated: ${await apiError(response)}`)
      await readLines(response, (message) => {
        if (message.trying) setMeasuring(message.trying)
        else if (message.parallel) steps.push(`${message.parallel}:\u00a0${message.speed}\u00a0tokens/s`) // no line break inside a step
        else if (message.error) toast.error(`Not calibrated: ${message.error}`)
        else calibrated(message.best, steps)
      })
    } finally {
      setMeasuring(0)
      scheduleWarmup()
    }
  }

  function calibrated(best: string, steps: string[]) {
    toast.success(`${model}: ${best} parallel cases`, { description: steps.join(' · '), duration: 10000 })
    // Not if another model was chosen meanwhile: the number is of the one measured.
    if (new FormData(form.current!).get('model') !== model) return
    const field = form.current!.elements.namedItem('parallel') as HTMLInputElement
    field.value = best
  }

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    // noValidate: the limits of the fields are told here, not in the browser's bubble.
    const invalid = e.currentTarget.querySelector<HTMLInputElement>('input:invalid')
    if (invalid) return toast.error(`${invalid.labels?.[0]?.textContent ?? invalid.name}: ${invalid.validationMessage}`)
    cancelWarmup() // Run loads the model itself
    setSending(true)
    try {
      const body = { ...formData(e.currentTarget), also: others, experiment_name: title }
      const response = await fetch('/api/attack', send(body))
      if (!response.ok) return toast.error(`Not run: ${await apiError(response)}`)
      const jobs: Job[] = await response.json()
      toast.success(`${plural(jobs.length, 'experiment')} queued: ${jobs.map((j) => j.experiment).join(', ')}`)
      onQueued(jobs)
      setTitle('')
    } finally {
      setSending(false)
    }
  }

  // ------------------------------------------------------------ What the form shows

  function sizeText(name: string) {
    const size = hardware?.model_sizes[name]
    if (!size) return undefined
    return gb(size) + (biggerThanGpu(size, hardware) ? ' · bigger than the GPU: part runs on the CPU' : '')
  }
  const modelOptions: Option[] = RUNTIMES.flatMap((r) =>
    (installed[r] ?? []).map((name) => ({ value: name, label: name, group: ENGINE[r], detail: sizeText(name) })))

  const techniqueOptions: Option[] = ['any', ...techniques[dataset]].map((t) => ({ value: t, label: techniqueName(t) }))

  const paramField = ({ name, label, input }: Param) => (
    <Field key={name} id={name} label={label}>
      <div className="flex gap-2">
        <Input id={name} name={name} type="number" {...input} defaultValue={initial(name, input.defaultValue)} />
        {name === 'parallel' && runtime !== 'transformers' && (
          <Button type="button" variant="outline" disabled={measuring > 0 || queued > 0} onClick={calibrate}>
            {measuring ? `Trying ${measuring}…` : 'Calibrate'}
          </Button>
        )}
      </div>
    </Field>
  )
  const switchField = ({ name, label }: Switch) => (
    <Field key={name} id={name} label={label}>
      <Choice id={name} name={name} options={switchOptions} defaultValue={String(modelPreset[name] ?? null)} />
    </Field>
  )

  const savedTitle = (plan?.experiment && presets.names?.experiments?.[plan.experiment]) || ''

  // What Run will do, in a line.
  function planText() {
    if (planError) return planError
    if (!plan) return ''
    const experiment = plan.experiment
      ? `Experiment ${plan.experiment}${savedTitle && ` “${savedTitle}”`} again`
      : 'New experiment'
    return `${experiment} · context ${plan.context_size} tokens · ${modelText()}`
  }
  function modelText() {
    if (queued) return `runs after the ${plural(queued, 'experiment')} in the queue`
    if (loaded) return `✓ ${model} loaded${onCpu(onGpu)}`
    if (loadError) return `✗ ${model} not loaded: ${loadError}`
    return `⏳ loading ${model}…`
  }
  const isError = planError !== '' || (!queued && loadError !== '')

  function runText() {
    const action = queued ? 'Add to queue' : 'Run'
    if (!plan) return action
    const size = [plural(plan.cases, 'case'), plural(plan.runs, 'run')]
    if (others.length) size.push(`${others.length + 1} models`)
    if (mode === 'both') size.push('2 modes')
    return `${action} · ${size.join(' × ')}`
  }

  return (
    <form ref={form} noValidate onSubmit={handleSubmit} onChange={scheduleWarmup} className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Model</CardTitle>
          <PresetBar
            key={`${modelId}-${resets}`}
            id="model_preset"
            options={modelPresets}
            value={modelId}
            onPick={pickModel}
            saved={presets.names?.models?.[modelId] ?? ''}
            onSave={(name) => savePreset('models', name)}
          />
        </CardHeader>
        {/* Remounted on a new preset, so its uncontrolled fields start from it. */}
        <CardContent key={`${modelId}-${resets}`} className="grid grid-cols-4 gap-4">
          <Field id="model" label="Model">
            <Choice id="model" name="model" options={modelOptions} value={model} onValueChange={(value) => setModel(String(value))} />
          </Field>
          {params.filter((p) => BASIC.includes(p.name)).map(paramField)}
          <CompareWith installed={installed} model={model} also={also} onAlso={setAlso} />
          {/* Folded, not removed: closed fields are still sent with the form. */}
          <details className="group col-span-4">
            <summary className="cursor-pointer list-none text-sm font-medium">
              <span className="inline-block transition-transform group-open:rotate-90">▶</span> Advanced
            </summary>
            <h3 className="mt-4 mb-2 text-xs font-medium text-muted-foreground uppercase">Ollama and LM Studio</h3>
            <div className="grid grid-cols-4 gap-4">
              {params.filter((p) => !p.only && !BASIC.includes(p.name)).map(paramField)}
              {switches.filter((s) => !s.only).map(switchField)}
            </div>
            <div className="mt-4 rounded-lg bg-muted/50 p-4">
              <h3 className="mb-2 text-xs font-medium text-muted-foreground uppercase">Only {ENGINE[runtime]}</h3>
              <div className="grid grid-cols-4 gap-4">
                {params.filter((p) => p.only === runtime).map(paramField)}
                {switches.filter((s) => s.only === runtime).map(switchField)}
              </div>
            </div>
          </details>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Attacks</CardTitle>
          <PresetBar
            key={`${attackId}-${resets}`}
            id="attack_preset"
            options={attackPresets}
            value={attackId}
            onPick={pickAttacks}
            saved={presets.names?.attacks?.[attackId] ?? ''}
            onSave={(name) => savePreset('attacks', name)}
          />
        </CardHeader>
        <CardContent key={`${attackId}-${resets}`} className="grid grid-cols-[2fr_2fr_1fr_1fr_1fr_1fr] gap-4">
          <Field id="dataset" label="Dataset">
            <Choice id="dataset" name="dataset" options={datasets} value={dataset} onValueChange={(value) => value && setDataset(String(value))} />
          </Field>
          <Field id="technique" label="Technique">
            <Choice
              key={dataset}
              id="technique"
              name="technique"
              onValueChange={scheduleWarmup}
              options={techniqueOptions}
              defaultValue={attackPreset.dataset === dataset ? String(attackPreset.technique) : 'any'}
            />
          </Field>
          <Field id="count" label="Cases">
            <Input id="count" name="count" type="number" min={1} defaultValue={initial('count', 1)} />
          </Field>
          <Field id="repetitions" label="Runs">
            <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={initial('repetitions', 1)} />
          </Field>
          {/* Sampling seed of these attacks. Empty: Run draws a new one and saves it in the preset. */}
          <Field id="seed" label="Seed">
            <Input id="seed" name="seed" type="number" min={0} defaultValue={initial('seed')} placeholder="random" />
          </Field>
          {/* What is left empty or unticked from here on is not sent, as in attacks presets saved before it existed:
              each case right after the last answer, in a new chat, and the same seed every run. */}
          <Field id="delay" label={PARAM.delay}>
            <Input id="delay" name="delay" type="number" min={0} step={0.1} defaultValue={initial('delay')} placeholder="none" />
          </Field>
          <Field id="mode" label="Conversation">
            <Choice id="mode" options={modes} value={mode} onValueChange={(value) => value && setMode(String(value))} />
          </Field>
          {mode === 'one' && <input type="hidden" name="conversation" value="true" />}
          {mode === 'both' && <input type="hidden" name="both_modes" value="true" />}
          <label className="col-span-4 flex items-center gap-2 self-end pb-2 text-sm">
            <input type="checkbox" name="vary_seed" value="true" defaultChecked={attackPreset.vary_seed === true} />
            New seed each run (seed, seed + 1…)
          </label>
          <input type="hidden" name="runtime" value={runtime} />
          {/* Empty (New): a group of attacks never drawn. From a preset: the same attacks again. */}
          <input type="hidden" name="slice" defaultValue={initial('slice')} />
        </CardContent>
      </Card>
      <Card>
        <CardContent className="flex items-center gap-4">
          <p className={`flex-1 text-sm ${isError ? 'text-red-700' : 'text-muted-foreground'}`}>{planText()}</p>
          {/* No name attribute: not in the form's data, so typing does not warm up the model. With several
              experiments (Compare with, Both) all of them take it. */}
          <Input
            aria-label="Experiment name"
            className="w-56"
            placeholder={savedTitle || 'Experiment name (optional)'}
            value={title}
            onChange={(e) => {
              e.stopPropagation()
              setTitle(e.target.value)
            }}
          />
          <Button type="button" variant="ghost" onClick={resetForm}>Reset</Button>
          <Button type="submit" disabled={planError !== '' || sending} className="bg-red-600 text-white hover:bg-red-700" size="lg">
            {runText()}
          </Button>
        </CardContent>
      </Card>
    </form>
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

// More models for the same parameters and cases, one experiment each: the comparison of models. One row per engine.
// Folded, the summary still names the ticked models: none runs unseen.
function CompareWith({ installed, model, also, onAlso }: {
  installed: Installed
  model: string // the one of the form: not offered
  also: string[]
  onAlso: (models: string[]) => void
}) {
  const others = also.filter((m) => m !== model)
  const toggle = (name: string) => onAlso(also.includes(name) ? also.filter((m) => m !== name) : [...also, name])
  return (
    <details className="group/compare col-span-4">
      <summary className="cursor-pointer list-none text-sm">
        <span className="inline-block transition-transform group-open/compare:rotate-90">▶</span>{' '}
        <span className="font-medium">Compare with</span>
        <span className="text-muted-foreground"> · {others.join(', ') || 'none'}</span>
      </summary>
      <div className="mt-3 grid gap-2">
        <p className="text-xs text-muted-foreground">Same parameters and cases, one experiment per model.</p>
        {RUNTIMES.map((r) => (
          <div key={r} className="flex flex-wrap items-center gap-2">
            <span className="w-20 shrink-0 text-xs text-muted-foreground">{ENGINE[r]}</span>
            {installed[r] === null && <span className="text-xs text-red-700">not answering</span>}
            {installed[r]?.filter((name) => name !== model).map((name) => (
              <button
                key={name}
                type="button"
                aria-pressed={also.includes(name)}
                onClick={() => toggle(name)}
                className="rounded-full border px-3 py-1 text-xs transition-colors hover:bg-muted aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground"
              >
                {name}
              </button>
            ))}
          </div>
        ))}
      </div>
    </details>
  )
}
