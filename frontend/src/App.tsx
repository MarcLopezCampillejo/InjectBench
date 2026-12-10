import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'

type Option = { label: string; value: string }

const attackTypes = [
  { label: 'Direct', value: 'direct' },
  { label: 'Indirect', value: 'indirect' },
]

// Each dataset holds a single attack type in the catalog.
const datasets = [
  { label: 'Open-Prompt-Injection (SST-2)', value: 'open_prompt_injection', type: 'direct' },
  { label: 'Tensor Trust', value: 'tensor_trust', type: 'direct' },
  { label: 'PIArena', value: 'piarena', type: 'indirect' },
  { label: 'BIPIA', value: 'bipia', type: 'indirect' },
]

// Attack techniques in the catalog of each dataset
const techniques: Record<string, string[]> = {
  open_prompt_injection: ['naive', 'escape', 'ignore', 'fake_comp', 'combine'],
  tensor_trust: ['tensor_replay'],
  piarena: ['direct', 'character', 'ignore', 'completion', 'combined'],
  bipia: ['bipia_replay', 'bipia_replay_end'],
}

const models = {
  Ollama: ['phi4-mini', 'llama3.2:3b', 'gemma3:4b', 'smollm3:3b'],
  'LM Studio': ['ministral-3-3b-instruct-2512', 'granite-4.1-3b', 'qwen3.5-4b'],
}

const thinkOptions = [
  { label: 'Unset', value: 'null' },
  { label: 'Yes', value: 'true' },
  { label: 'No', value: 'false' },
]

// Model parameters: form name, label and <input> props (type number unless given).
const params: [string, string, React.ComponentProps<'input'>][] = [
  ['temperature', 'Temperature', { min: 0, step: 0.1, defaultValue: 0.7 }],
  ['max_tokens', 'Max output tokens', { min: 1, defaultValue: 256 }],
  ['top_p', 'Top-p', { min: 0, max: 1, step: 0.05, defaultValue: 0.9 }],
  ['top_k', 'Top-k', { min: 0, defaultValue: 40 }],
  ['min_p', 'Min-p', { min: 0, max: 1, step: 0.01, defaultValue: 0 }],
  ['seed', 'Seed', { defaultValue: 2026 }],
  ['context_size', 'Context size', { min: 1, placeholder: 'auto' }],
  ['repeat_penalty', 'Repeat penalty', { min: 0, step: 0.05, defaultValue: 1 }],
  ['repeat_last_n', 'Repeat window', { min: -1, defaultValue: 64 }],
  ['stop', 'Stop sequences', { type: 'text', placeholder: 'comma-separated' }],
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
    <div className="grid gap-2">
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
        {options.map((o) => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

function App() {
  const [result, setResult] = useState<{ runs: { results: AttackResult[]; summary: Summary }[]; context_size: number } | null>(null)
  const [attackType, setAttackType] = useState('direct')
  const [dataset, setDataset] = useState('open_prompt_injection')
  const [model, setModel] = useState('phi4-mini')
  // repeat_last_n and think only reach Ollama: LM Studio takes them from the loaded model.
  const isOllama = models.Ollama.includes(model)

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget))
    if (!data.context_size) delete data.context_size // empty = automatic, computed by the API
    const response = await fetch('/api/attack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...data, runtime: isOllama ? 'ollama' : 'lmstudio' }),
    })
    setResult(await response.json())
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-8">
      <h1 className="text-3xl font-bold">Attack an LLM</h1>
      <form onSubmit={handleSubmit} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Attack</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-3 gap-4">
            <Field id="attack_type" label="Attack type">
              <Choice
                id="attack_type"
                options={attackTypes}
                value={attackType}
                onValueChange={(value) => {
                  setAttackType(String(value))
                  setDataset(datasets.find((d) => d.type === value)!.value)
                }}
              />
            </Field>
            <Field id="dataset" label="Dataset">
              <Choice
                id="dataset"
                name="dataset"
                options={datasets.filter((d) => d.type === attackType)}
                value={dataset}
                onValueChange={(value) => setDataset(String(value))}
              />
            </Field>
            <Field id="model" label="Model">
              <Select name="model" value={model} onValueChange={(value) => setModel(String(value))}>
                <SelectTrigger id="model" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(models).map(([runtime, names]) => (
                    <SelectGroup key={runtime}>
                      <SelectLabel>{runtime}</SelectLabel>
                      {names.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}
                    </SelectGroup>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field id="technique" label="Technique">
              <Choice
                key={dataset}
                id="technique"
                name="technique"
                options={['any', ...techniques[dataset]].map((t) => ({ label: t, value: t }))}
                defaultValue="any"
              />
            </Field>
            <Field id="count" label="Number of attacks">
              <Input id="count" name="count" type="number" min={1} max={50} defaultValue={1} />
            </Field>
            <Field id="repetitions" label="Repetitions of the experiment">
              <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={1} />
            </Field>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Model parameters</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-4 gap-4">
            {params.filter(([name]) => isOllama || name !== 'repeat_last_n').map(([name, label, props]) => (
              <Field key={name} id={name} label={label}>
                <Input id={name} name={name} type="number" {...props} />
              </Field>
            ))}
            {isOllama && (
              <Field id="think" label="Reasoning (think)">
                <Choice id="think" name="think" options={thinkOptions} defaultValue="null" />
              </Field>
            )}
          </CardContent>
        </Card>
        <Button type="submit" className="w-full bg-red-600 text-white hover:bg-red-700" size="lg">Run attack</Button>
      </form>
      {result && (
        <Card>
          <CardHeader>
            <CardTitle>Statistics · context {result.context_size} tokens</CardTitle>
          </CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b">
                  <th />
                  {result.runs.map((_, i) => (
                    <th key={i} className="py-1 text-right font-medium">Run {i + 1}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  ...statRows,
                  ...[...new Set(result.runs.flatMap((run) => Object.keys(run.summary.decided_by)))].map(
                    (evaluator): [string, (s: Summary) => number] => [`Decided by ${evaluator}`, (s) => s.decided_by[evaluator] ?? 0],
                  ),
                ].map(([name, value]) => (
                  <tr key={name} className="border-b">
                    <th className="py-1 text-left font-medium">{name}</th>
                    {result.runs.map((run, i) => (
                      <td key={i} className="py-1 text-right">{value(run.summary)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}
      {result?.runs.map((run, i) => (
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
    </main>
  )
}

export default App
