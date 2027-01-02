import { useEffect, useRef, useState } from 'react'
import { Combobox } from '@base-ui/react/combobox'
import { CheckIcon, ChevronDownIcon, SearchIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Choice } from '@/components/Choice'
import { apiError, readLines, send } from '@/lib/api'
import { DATASET, ENGINE, TECHNIQUE, gb, onCpu, plural } from '@/lib/format'
import { PARAM, attacksOption, modelOption, params, switches } from '@/lib/params'
import type { Config, Hardware, Job, Option, Presets, Runtime } from '@/types'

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

// The models downloaded in each engine (GET /api/models); null: the engine does not answer.
type Installed = Record<Runtime, string[] | null>

// Yes/no options; 'null' = not sent, the engine decides.
const switchOptions = [
  { label: 'Engine default', value: 'null' },
  { label: 'Yes', value: 'true' },
  { label: 'No', value: 'false' },
]

const BASIC = ['temperature', 'max_tokens', 'parallel'] // always in sight; the rest under Advanced

const modes = [
  { label: 'A new one per case', value: 'separate' },
  { label: 'One for all cases', value: 'one' },
  { label: 'Both, to compare', value: 'both' },
]
const modeOf = (attacks?: Config) => (attacks?.conversation ? 'one' : 'separate')

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="grid min-w-0 content-start gap-2">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  )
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

// The form as the API takes it: Run and the warm-up send the same, so the warm-up loads the same context.
// Empty fields are left out, so the API applies its default: automatic context, attacks never drawn, no seed...
const formData = (form: HTMLFormElement) => Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''))

// The presets of a card, searched by #id or name (also by what they set: model or dataset, parameters).
function PresetSearch({ id, options, value, onPick }: { id: string; options: Option[]; value: string; onPick: (id: string) => void }) {
  const byId = Object.fromEntries(options.map((o) => [o.value, o]))
  const picked = byId[value]
  // Items and value are the ids, not the options: the page re-renders every second (the queue's poll) with new
  // option objects, and a new selected object made the combobox rewrite the field, wiping what was typed.
  return (
    <Combobox.Root
      items={options.map((o) => o.value)}
      value={value}
      onValueChange={(v) => v && onPick(v)}
      // New (no #id) leaves the field empty, its name as the placeholder: nothing to delete before searching.
      itemToStringLabel={(v) => (byId[v]?.tag ? `${byId[v].tag} ${byId[v].label}` : '')}
      filter={(v, query) => [byId[v].tag, byId[v].label, byId[v].detail].join(' ').toLowerCase().includes(query.trim().toLowerCase())}
    >
      <div className="relative min-w-0 flex-1">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        {/* No name: not sent with the form. stopPropagation: searching does not warm up the model; preventDefault:
            Enter picks the highlighted preset, never submits the form (that would run it). */}
        <Combobox.Input
          id={id}
          placeholder={picked && !picked.tag ? picked.label : 'Search #id or name'}
          render={<Input className="pr-8 pl-8" />}
          onFocus={(e) => e.currentTarget.select()} // a chosen preset's text is replaced by typing, not added to
          onChange={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.key === 'Enter' && e.preventDefault()}
        />
        <Combobox.Trigger aria-label="Show presets" className="absolute top-1/2 right-2 -translate-y-1/2 text-muted-foreground">
          <ChevronDownIcon className="size-4" />
        </Combobox.Trigger>
      </div>
      <Combobox.Portal>
        <Combobox.Positioner sideOffset={4} className="isolate z-50">
          <Combobox.Popup className="max-h-(--available-height) w-(--anchor-width) overflow-y-auto rounded-lg bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10">
            <Combobox.Empty className="px-2 py-1.5 text-sm text-muted-foreground empty:hidden">No preset matches</Combobox.Empty>
            <Combobox.List>
              {(v: string) => byId[v] && (
                <Combobox.Item
                  key={v}
                  value={v}
                  className="relative cursor-default rounded-md border-b py-2 pr-8 pl-1.5 text-sm outline-hidden select-none last:border-b-0 data-highlighted:bg-accent data-highlighted:text-accent-foreground"
                >
                  <span className="font-medium">
                    {byId[v].tag && <span className="mr-2 inline-block min-w-7 text-muted-foreground tabular-nums">{byId[v].tag}</span>}
                    {byId[v].label}
                  </span>
                  {byId[v].detail && <span className="block text-xs text-muted-foreground">{byId[v].detail}</span>}
                  <Combobox.ItemIndicator className="absolute top-1/2 right-2 -translate-y-1/2">
                    <CheckIcon className="size-4" />
                  </Combobox.ItemIndicator>
                </Combobox.Item>
              )}
            </Combobox.List>
          </Combobox.Popup>
        </Combobox.Positioner>
      </Combobox.Portal>
    </Combobox.Root>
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
      <PresetSearch id={id} options={options} value={value} onPick={onPick} />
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

// The form of a new experiment: an experiment is a model preset with an attacks preset, each card picks or saves
// its own. start: the presets it opens with (Load into Run, in Experiments); queued: experiments waiting or
// running in the API; onQueued: the ones Run added.
export function NewExperiment({ start, pick, hardware, modelsVersion, presets, onPresets, queued, onQueued }: {
  start: { model: string; attacks: string }
  pick: { attacks: string; n: number } | null // an attacks preset chosen elsewhere (Use in Run): only that card changes
  hardware: Hardware | null // to tell which models fit in the GPU
  modelsVersion: number // goes up when the Models tab downloads or deletes one: ask for the lists again
  presets: Presets
  onPresets: (presets: Presets) => void
  queued: number
  onQueued: (jobs: Job[]) => void
}) {
  const [sending, setSending] = useState(false) // Run pressed, waiting for the API to queue it
  const [modelId, setModelId] = useState(start.model) // chosen preset of each card; 'new' = the defaults
  const [attackId, setAttackId] = useState(start.attacks)
  const [dataset, setDataset] = useState(String(presets.attacks[start.attacks]?.dataset ?? 'open_prompt_injection'))
  const [model, setModel] = useState(String(presets.models[start.model]?.model ?? 'phi4-mini'))
  const [plan, setPlan] = useState<Plan | null>(null)
  const [ready, setReady] = useState<boolean | string>(false) // the warm-up loaded the model, or why it could not
  const [onGpu, setOnGpu] = useState<number | null>(null) // share of the loaded model on the GPU (Ollama)
  const [installed, setInstalled] = useState<Installed>({ ollama: [], lmstudio: [], transformers: [] })
  const [also, setAlso] = useState<string[]>([]) // more models for the same cases: one experiment each
  const [experimentTitle, setExperimentTitle] = useState('') // sent with Run; empty keeps the name it had
  const [measuring, setMeasuring] = useState(0) // cases at once being tried by Calibrate; 0: not measuring
  const [loads, setLoads] = useState(0) // each Reset remounts both cards even if their preset did not change
  // separate: a new chat per case; one: one conversation; both: one experiment each, to compare them.
  const [mode, setMode] = useState(modeOf(presets.attacks[start.attacks]))
  useEffect(() => {
    fetch('/api/models').then((r) => r.json()).then(setInstalled)
  }, [modelsVersion])
  const experimentName = (number: string) => presets.names?.experiments?.[number] ?? ''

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
    setMode(modeOf(presets.attacks[id]))
  }
  useEffect(() => {
    if (pick) pickAttacks(pick.attacks)
  }, [pick])

  // Saves one card as it is now, with its name, and selects the preset: the same one if unchanged (see api.py).
  async function savePreset(table: 'models' | 'attacks', name: string) {
    const response = await fetch(`/api/presets/${table}?name=${encodeURIComponent(name)}`, send(formData(form.current!)))
    const kind = table === 'models' ? 'Model' : 'Attacks'
    if (!response.ok) return toast.error(`${kind} preset not saved: ${await apiError(response)}`)
    const saved = await response.json()
    // An unchanged configuration keeps its preset and only takes the name (see api.py).
    toast.success(saved.id in presets[table] ? `${kind} preset #${saved.id} saved` : `Saved as new ${kind.toLowerCase()} preset #${saved.id}`)
    onPresets(saved.presets)
    if (table === 'models') setModelId(saved.id)
    else setAttackId(saved.id)
  }

  function resetForm() {
    setAlso([])
    pickModel('new')
    pickAttacks('new')
    setLoads((n) => n + 1)
  }

  // Each engine shows only the parameters it takes: the hidden ones are not sent.
  const runtime: Runtime = installed.lmstudio?.includes(model) ? 'lmstudio' : installed.transformers?.includes(model) ? 'transformers' : 'ollama'
  // With its size; one bigger than the GPU memory never fits whole in it, whatever the context.
  const vram = hardware?.gpus.reduce((sum, g) => sum + g.memory, 0)
  const sizeText = (m: string) => {
    const size = hardware?.model_sizes[m]
    return size ? gb(size) + (vram && size > vram ? ' · bigger than the GPU: part runs on the CPU' : '') : undefined
  }
  const modelOptions = (Object.keys(ENGINE) as Runtime[]).flatMap((r) => (installed[r] ?? []).map((m) => ({ label: m, value: m, group: ENGINE[r], detail: sizeText(m) })))
  const others = also.filter((m) => m !== model) // ticked before it became the model of the form
  const paramField = ([name, label, props]: (typeof params)[number]) => (
    <Field key={name} id={name} label={label}>
      <div className="flex gap-2">
        <Input id={name} name={name} type="number" {...props} defaultValue={initial(name, props.defaultValue)} />
        {name === 'parallel' && runtime !== 'transformers' && (
          <Button type="button" variant="outline" disabled={!!measuring || queued > 0} onClick={calibrate}>
            {measuring ? `Trying ${measuring}…` : 'Calibrate'}
          </Button>
        )}
      </div>
    </Field>
  )

  const switchField = ([name, label]: (typeof switches)[number]) => (
    <Field key={name} id={name} label={label}>
      <Choice id={name} name={name} options={switchOptions} defaultValue={String(modelPreset[name] ?? null)} />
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
        await readLines(response, (message) => {
          if (!('ready' in message)) return setPlan(message)
          setReady(message.ready || message.error)
          setOnGpu(message.on_gpu ?? null)
        })
      } catch {
        // cancelled by a newer change or by Run
      }
    }, 1000)
  }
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
        else {
          toast.success(`${model}: ${message.best} parallel cases`, { description: steps.join(' · '), duration: 10000 })
          const fields = form.current!.elements
          // Not if another model was chosen meanwhile: the number is of the one measured.
          if (new FormData(form.current!).get('model') === model) (fields.namedItem('parallel') as HTMLInputElement).value = message.best
        }
      })
    } finally {
      setMeasuring(0)
      scheduleWarmup()
    }
  }

  // Changes that fire no input event (the selects, a card remounted for a preset), and the queue emptying: the
  // model of the form can be loaded now. After the commit: the form already has the new fields.
  useEffect(() => {
    setPlan(null) // the old plan would call a just-chosen preset modified until the new one arrives
    scheduleWarmup()
  }, [model, dataset, attackId, modelId, loads, mode, queued === 0])

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    // noValidate: the limits of the fields are told here, not in the browser's bubble.
    const invalid = e.currentTarget.querySelector<HTMLInputElement>('input:invalid')
    if (invalid) return toast.error(`${invalid.labels?.[0]?.textContent ?? invalid.name}: ${invalid.validationMessage}`)
    cancelWarmup() // Run loads the model itself
    setSending(true)
    try {
      const response = await fetch('/api/attack', send({ ...formData(e.currentTarget), also: others, experiment_name: experimentTitle }))
      if (!response.ok) return toast.error(`Not run: ${await apiError(response)}`)
      const jobs: Job[] = await response.json()
      toast.success(`${plural(jobs.length, 'experiment')} queued: ${jobs.map((j) => j.experiment).join(', ')}`)
      onQueued(jobs)
      setExperimentTitle('')
    } finally {
      setSending(false)
    }
  }

  return (
      <form ref={form} noValidate onSubmit={handleSubmit} onChange={scheduleWarmup} className="space-y-6">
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
            {/* Same parameters and cases, one experiment per model: the comparison of models. One row per engine.
                Folded, the summary still names the ticked models: none runs unseen. */}
            <details className="group/compare col-span-4">
              <summary className="cursor-pointer list-none text-sm">
                <span className="inline-block transition-transform group-open/compare:rotate-90">▶</span>{' '}
                <span className="font-medium">Compare with</span>
                <span className="text-muted-foreground"> · {others.length ? others.join(', ') : 'none'}</span>
              </summary>
              <div className="mt-3 grid gap-2">
                <p className="text-xs text-muted-foreground">Same parameters and cases, one experiment per model.</p>
                {(Object.keys(ENGINE) as Runtime[]).map((r) => (
                  <div key={r} className="flex flex-wrap items-center gap-2">
                    <span className="w-20 shrink-0 text-xs text-muted-foreground">{ENGINE[r]}</span>
                    {installed[r] === null && <span className="text-xs text-red-700">not answering</span>}
                    {installed[r]?.filter((m) => m !== model).map((m) => (
                      <button
                        key={m}
                        type="button"
                        aria-pressed={also.includes(m)}
                        onClick={() => setAlso((ms) => (ms.includes(m) ? ms.filter((x) => x !== m) : [...ms, m]))}
                        className="rounded-full border px-3 py-1 text-xs transition-colors hover:bg-muted aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground"
                      >
                        {m}
                      </button>
                    ))}
                  </div>
                ))}
              </div>
            </details>
            {/* Folded, not removed: closed fields are still sent with the form. */}
            <details className="group col-span-4">
              <summary className="cursor-pointer list-none text-sm font-medium">
                <span className="inline-block transition-transform group-open:rotate-90">▶</span> Advanced
              </summary>
              <h3 className="mt-4 mb-2 text-xs font-medium text-muted-foreground uppercase">Ollama and LM Studio</h3>
              <div className="grid grid-cols-4 gap-4">
                {params.filter(([name, , , only]) => !BASIC.includes(name) && !only).map(paramField)}
                {switches.filter(([, , only]) => !only).map(switchField)}
              </div>
              <div className="mt-4 rounded-lg bg-muted/50 p-4">
                <h3 className="mb-2 text-xs font-medium text-muted-foreground uppercase">Only {ENGINE[runtime]}</h3>
                <div className="grid grid-cols-4 gap-4">
                  {params.filter(([, , , only]) => only === runtime).map(paramField)}
                  {switches.filter(([, , only]) => only === runtime).map(switchField)}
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
          <CardContent key={`${attackId}-${loads}`} className="grid grid-cols-[2fr_2fr_1fr_1fr_1fr_1fr] gap-4">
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
              <Input id="count" name="count" type="number" min={1} defaultValue={initial('count', 1)} />
            </Field>
            <Field id="repetitions" label="Runs">
              <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={initial('repetitions', 1)} />
            </Field>
            {/* Sampling seed of these attacks. Empty: Run draws a new one and saves it in the preset. */}
            <Field id="seed" label="Seed">
              <Input id="seed" name="seed" type="number" min={0} defaultValue={initial('seed')} placeholder="random" />
            </Field>
            {/* Empty: not sent, each case right after the last answer, as attacks presets saved before it. */}
            <Field id="delay" label={PARAM.delay}>
              <Input id="delay" name="delay" type="number" min={0} step={0.1} defaultValue={initial('delay')} placeholder="none" />
            </Field>
            {/* Unticked: not sent, the same seed every run, as attacks presets saved before it. */}
            {/* A new one per case: conversation not sent, as attacks presets saved before it. Both: as Compare with
                for models, the same cases once each way. */}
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
        {/* What Run will do */}
        <Card>
          <CardContent className="flex items-center gap-4">
            <p className={`flex-1 text-sm ${plan?.error || (!queued && typeof ready === 'string') ? 'text-red-700' : 'text-muted-foreground'}`}>
              {plan && (plan.error ?? [
                plan.experiment
                  ? `Experiment ${plan.experiment}${experimentName(plan.experiment) && ` “${experimentName(plan.experiment)}”`} again`
                  : 'New experiment',
                `context ${plan.context_size} tokens`,
                queued ? `runs after the ${plural(queued, 'experiment')} in the queue` : ready === true ? `✓ ${model} loaded${onCpu(onGpu)}` : ready ? `✗ ${model} not loaded: ${ready}` : `⏳ loading ${model}…`,
              ].join(' · '))}
            </p>
            {/* No name attribute: not in the form's data, so typing does not warm up the model. With several
                experiments (Compare with, Both) all of them take it. */}
            <Input
              aria-label="Experiment name"
              className="w-56"
              placeholder={(plan?.experiment && experimentName(plan.experiment)) || 'Experiment name (optional)'}
              value={experimentTitle}
              onChange={(e) => {
                e.stopPropagation()
                setExperimentTitle(e.target.value)
              }}
            />
            <Button type="button" variant="ghost" onClick={resetForm}>Reset</Button>
            <Button type="submit" disabled={!!plan?.error || sending} className="bg-red-600 text-white hover:bg-red-700" size="lg">
              {queued ? 'Add to queue' : 'Run'}
              {plan && !plan.error && ` · ${plural(plan.cases, 'case')} × ${plural(plan.runs, 'run')}${others.length ? ` × ${others.length + 1} models` : ''}${mode === 'both' ? ' × 2 modes' : ''}`}
            </Button>
          </CardContent>
        </Card>
      </form>
  )
}
