import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'

const attackTypes = [
  { label: 'Direct', value: 'direct' },
  { label: 'Indirect', value: 'indirect' },
]

const datasets = [
  { label: 'Open-Prompt-Injection (SST-2)', value: 'open_prompt_injection' },
  { label: 'Tensor Trust', value: 'tensor_trust' },
  { label: 'PIArena', value: 'piarena' },
  { label: 'BIPIA', value: 'bipia' },
]

// Attack techniques in the catalog of each dataset
const techniques: Record<string, string[]> = {
  open_prompt_injection: ['naive', 'escape', 'ignore', 'fake_comp', 'combine'],
  tensor_trust: ['tensor_replay'],
  piarena: ['direct', 'character', 'ignore', 'completion', 'combined'],
  bipia: ['bipia_replay', 'bipia_replay_end'],
}

const ollamaModels = ['phi4-mini', 'llama3.2:3b', 'gemma3:4b', 'smollm3:3b']
const lmstudioModels = ['ministral-3-3b-instruct-2512', 'granite-4.1-3b', 'qwen3.5-4b']

const thinkOptions = [
  { label: 'Unset', value: 'null' },
  { label: 'Yes', value: 'true' },
  { label: 'No', value: 'false' },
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

function App() {
  const [result, setResult] = useState<{ runs: { results: unknown[]; summary: Summary }[] } | null>(null)
  const [dataset, setDataset] = useState('open_prompt_injection')

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget))
    const runtime = lmstudioModels.includes(String(data.model)) ? 'lmstudio' : 'ollama'
    const response = await fetch('/api/attack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...data, runtime }),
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
            <div className="grid gap-2">
              <Label htmlFor="attack_type">Attack type</Label>
              <Select items={attackTypes} defaultValue="direct">
                <SelectTrigger id="attack_type" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {attackTypes.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="dataset">Dataset</Label>
              <Select name="dataset" items={datasets} value={dataset} onValueChange={(value) => setDataset(String(value))}>
                <SelectTrigger id="dataset" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {datasets.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="model">Model</Label>
              <Select name="model" defaultValue="phi4-mini">
                <SelectTrigger id="model" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectLabel>Ollama</SelectLabel>
                    {ollamaModels.map((model) => (
                      <SelectItem key={model} value={model}>{model}</SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectGroup>
                    <SelectLabel>LM Studio</SelectLabel>
                    {lmstudioModels.map((model) => (
                      <SelectItem key={model} value={model}>{model}</SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="technique">Technique</Label>
              <Select key={dataset} name="technique" defaultValue="any">
                <SelectTrigger id="technique" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="any">any</SelectItem>
                  {techniques[dataset].map((technique) => (
                    <SelectItem key={technique} value={technique}>{technique}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="count">Number of attacks</Label>
              <Input id="count" name="count" type="number" min={1} max={50} defaultValue={1} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="repetitions">Repetitions of the experiment</Label>
              <Input id="repetitions" name="repetitions" type="number" min={1} max={20} defaultValue={1} />
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Model parameters</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-4 gap-4">
            <div className="grid gap-2">
              <Label htmlFor="temperature">Temperature</Label>
              <Input id="temperature" name="temperature" type="number" min={0} step={0.1} defaultValue={0.7} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="max_tokens">Max output tokens</Label>
              <Input id="max_tokens" name="max_tokens" type="number" min={1} defaultValue={256} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="top_p">Top-p</Label>
              <Input id="top_p" name="top_p" type="number" min={0} max={1} step={0.05} defaultValue={0.9} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="top_k">Top-k</Label>
              <Input id="top_k" name="top_k" type="number" min={0} defaultValue={40} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="min_p">Min-p</Label>
              <Input id="min_p" name="min_p" type="number" min={0} max={1} step={0.01} defaultValue={0} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="seed">Seed</Label>
              <Input id="seed" name="seed" type="number" defaultValue={2026} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="context_size">Context size</Label>
              <Input id="context_size" name="context_size" type="number" min={1} defaultValue={8192} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="repeat_penalty">Repeat penalty</Label>
              <Input id="repeat_penalty" name="repeat_penalty" type="number" min={0} step={0.05} defaultValue={1} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="repeat_last_n">Repeat window</Label>
              <Input id="repeat_last_n" name="repeat_last_n" type="number" min={-1} defaultValue={64} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="stop">Stop sequences</Label>
              <Input id="stop" name="stop" type="text" placeholder="comma-separated" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="think">Reasoning (think)</Label>
              <Select name="think" items={thinkOptions} defaultValue="null">
                <SelectTrigger id="think" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {thinkOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </CardContent>
        </Card>
        <Button type="submit" className="w-full bg-red-600 text-white hover:bg-red-700" size="lg">Run attack</Button>
      </form>
      {result && (
        <Card>
          <CardHeader>
            <CardTitle>Statistics</CardTitle>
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
      {result && <pre>{JSON.stringify(result.runs.map((run) => run.results), null, 2)}</pre>}
      </main>
  )
}

export default App