import { useEffect, useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { Choice } from '@/components/Choice'
import { apiError, readLines, send } from '@/lib/api'
import { ENGINE, gb } from '@/lib/format'
import type { Hardware, Runtime } from '@/types'

// A downloaded model as GET /api/models/details gives it; null: the engine does not answer.
type Model = { name: string; size: number; family: string | null; parameters: string | null; quantization: string | null
  context: number | null; capabilities: string[]; loaded: boolean }
// completion: every chat model has it; trained_for_tool_use: LM Studio's name for tools.
const CAPABILITY: Record<string, string> = { completion: '', trained_for_tool_use: 'tools' }
// Where to find names to download, and how they are written.
const CATALOG: Record<Runtime, { url: string; example: string }> = {
  ollama: { url: 'https://ollama.com/library', example: 'qwen3:4b or hf.co/user/repo:Q4_K_M' },
  lmstudio: { url: 'https://lmstudio.ai/models', example: 'qwen/qwen3-4b or a Hugging Face link' },
  transformers: { url: 'https://huggingface.co/models', example: 'a Hugging Face repo: HuggingFaceTB/SmolLM2-135M-Instruct' },
}
// A model file or folder on this PC, as GET /api/models/inspect reads it before importing it.
type Found = { format: 'gguf' | 'safetensors' | 'lora'; name: string; size: number; architecture: string | null
  context: number | null; chat_template: boolean | null; base: string | null }

// The models of each engine with their details, and a form to download more. onChange: one was downloaded or
// deleted, so the Run form asks for its list again.
export function Models({ hardware, onChange }: { hardware: Hardware | null; onChange: () => void }) {
  const [models, setModels] = useState<Record<Runtime, Model[] | null> | null>(null)
  const [runtime, setRuntime] = useState<Runtime>('ollama')
  const [name, setName] = useState('')
  const [progress, setProgress] = useState<{ model: string; done: number; total: number } | null>(null) // while downloading
  const [path, setPath] = useState('') // of a model to import
  const [found, setFound] = useState<Found | null>(null)
  const [target, setTarget] = useState<{ runtime: Runtime; name: string }>({ runtime: 'ollama', name: '' }) // where it goes
  const [importing, setImporting] = useState(false)
  const refresh = () => fetch('/api/models/details').then((r) => r.json()).then(setModels)
  useEffect(() => {
    refresh()
  }, [])
  const vram = hardware?.gpus.reduce((sum, g) => sum + g.memory, 0)

  async function download(e: React.FormEvent) {
    e.preventDefault()
    const model = name.trim()
    setProgress({ model, done: 0, total: 0 })
    try {
      const response = await fetch('/api/models/pull', send({ runtime, model }))
      if (!response.ok) return toast.error(`Not downloaded: ${await apiError(response)}`)
      await readLines(response, (message) => {
        if (message.error) toast.error(`${model} not downloaded: ${message.error}`)
        else if (message.ready) {
          toast.success(`${model} downloaded in ${ENGINE[runtime]}`)
          setName('')
          refresh()
          onChange()
        } else setProgress({ model, done: message.done, total: message.total })
      })
    } finally {
      setProgress(null)
    }
  }

  async function remove(r: Runtime, model: string) {
    const response = await fetch(`/api/models/${r}/${encodeURIComponent(model)}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not deleted: ${await apiError(response)}`)
    toast.success(`${model} deleted from ${ENGINE[r]}`)
    refresh()
    onChange()
  }

  // What the file or folder holds, and where it can go: GGUF to Ollama or LM Studio, the rest to Transformers.
  async function check(e: React.FormEvent) {
    e.preventDefault()
    setFound(null)
    const response = await fetch(`/api/models/inspect?path=${encodeURIComponent(path.trim())}`)
    if (!response.ok) return toast.error(await apiError(response))
    const f: Found = await response.json()
    setFound(f)
    setTarget({ runtime: f.format === 'gguf' ? 'ollama' : 'transformers', name: f.name.toLowerCase().replace(/[^a-z0-9._-]+/g, '-') })
  }

  async function importModel() {
    setImporting(true)
    try {
      const response = await fetch('/api/models/import', send({ path: path.trim(), ...target }))
      if (!response.ok) return toast.error(`Not imported: ${await apiError(response)}`)
      toast.success(`${target.name} imported into ${ENGINE[target.runtime]}`)
      setPath('')
      setFound(null)
      refresh()
      onChange()
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Download a model</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={download} className="flex items-center gap-2">
            <div className="w-40">
              <Choice id="engine" options={(Object.keys(ENGINE) as Runtime[]).map((r) => ({ label: ENGINE[r], value: r }))}
                value={runtime} onValueChange={(value) => value && setRuntime(value as Runtime)} />
            </div>
            <Input aria-label="Model name" className="flex-1" placeholder={CATALOG[runtime].example} value={name} onChange={(e) => setName(e.target.value)} />
            <Button type="submit" disabled={!name.trim() || !!progress}>Download</Button>
          </form>
          {progress && (
            // No total yet (Ollama reading the manifest): an indeterminate bar.
            <Progress value={progress.total ? (100 * progress.done) / progress.total : null}>
              <ProgressLabel>
                {progress.model}{progress.total ? ` · ${gb(progress.done)} / ${gb(progress.total)}` : ' · downloading…'}
              </ProgressLabel>
            </Progress>
          )}
          {progress && runtime === 'ollama' && <p className="text-xs text-muted-foreground">Leaving the page stops it; downloading again resumes it.</p>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Import a model file</CardTitle>
          <CardDescription>
            A .gguf file (Ollama or LM Studio), or a Hugging Face folder with safetensors or a LoRA adapter (Transformers).
            Weights only: PyTorch .bin/.pt and models with their own code are refused.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={check} className="flex items-center gap-2">
            <Input aria-label="Path" className="flex-1" placeholder="/home/you/models/model.gguf or a folder" value={path}
              onChange={(e) => { setPath(e.target.value); setFound(null) }} />
            <Button type="submit" variant="outline" disabled={!path.trim()}>Check</Button>
          </form>
          {found && (
            <>
              <p className="text-sm">
                {{ gguf: 'GGUF', safetensors: 'Hugging Face safetensors', lora: 'LoRA adapter' }[found.format]}
                {found.architecture && ` · ${found.architecture}`} · {gb(found.size)}
                {found.context && ` · context ${found.context.toLocaleString()}`}
                {found.base && ` · base model ${found.base}`}
                {!!vram && found.size > vram && <span className="text-amber-800"> · bigger than the GPU{found.format !== 'gguf' && ': load it in 4 bits'}</span>}
                {found.chat_template === false && <span className="text-red-700"> · no chat template: it will answer badly</span>}
              </p>
              <div className="flex items-center gap-2">
                <div className="w-40">
                  <Choice id="target" value={target.runtime} onValueChange={(value) => value && setTarget((t) => ({ ...t, runtime: value as Runtime }))}
                    options={(found.format === 'gguf' ? ['ollama', 'lmstudio'] : ['transformers']).map((r) => ({ label: ENGINE[r as Runtime], value: r }))} />
                </div>
                <Input aria-label="Name" className="flex-1" value={target.name} onChange={(e) => setTarget((t) => ({ ...t, name: e.target.value }))} />
                <Button onClick={importModel} disabled={!target.name.trim() || importing}>{importing ? 'Importing…' : 'Import'}</Button>
              </div>
            </>
          )}
        </CardContent>
      </Card>
      {(Object.keys(ENGINE) as Runtime[]).map((r) => (
        <Card key={r}>
          <CardHeader>
            <CardTitle>{ENGINE[r]}</CardTitle>
            {r === 'lmstudio' && <CardDescription>Delete its models from LM Studio itself: it has no endpoint for it.</CardDescription>}
            {r === 'transformers' && <CardDescription>Run inside the API. Deleting an imported folder removes only its link: your files stay.</CardDescription>}
          </CardHeader>
          <CardContent>
            {!models ? <p className="text-sm text-muted-foreground">Loading…</p>
              : models[r] === null ? <p className="text-sm text-red-700">Not answering: start it (backend/motores.sh)</p>
              : !models[r].length ? <p className="text-sm text-muted-foreground">No models downloaded.</p>
              : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left">
                      <th className="py-1 font-medium">Model</th>
                      <th className="py-1 font-medium">Parameters</th>
                      <th className="py-1 font-medium">Quantization</th>
                      <th className="py-1 text-right font-medium">Size</th>
                      <th className="py-1 text-right font-medium">Max context</th>
                      <th className="py-1 pl-4 font-medium">Capabilities</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {models[r].map((m) => (
                      <tr key={m.name} className="border-b">
                        <td className="py-1 pr-2">
                          {m.name}
                          {m.loaded && <span className="ml-2 rounded bg-green-100 px-1.5 py-0.5 text-xs text-green-900">loaded</span>}
                          {m.family && <span className="block text-xs text-muted-foreground">{m.family}</span>}
                        </td>
                        <td className="py-1">{m.parameters ?? '—'}</td>
                        <td className="py-1">{m.quantization ?? '—'}</td>
                        <td className="py-1 text-right">
                          {gb(m.size)}
                          {/* Bigger than the GPU: part of it always runs on the CPU, whatever the context. */}
                          {!!vram && m.size > vram && <span className="block text-xs text-amber-800">bigger than the GPU</span>}
                        </td>
                        <td className="py-1 text-right tabular-nums">{m.context?.toLocaleString() ?? '—'}</td>
                        <td className="py-1 pl-4">
                          {m.capabilities.map((c) => CAPABILITY[c] ?? c).filter(Boolean).map((c) => (
                            <span key={c} className="mr-1 rounded bg-muted px-1.5 py-0.5 text-xs">{c}</span>
                          ))}
                        </td>
                        <td className="w-8 py-1">
                          {r !== 'lmstudio' && (
                            <Button variant="ghost" size="icon-sm" aria-label={`Delete ${m.name}`} className="text-muted-foreground hover:text-red-700"
                              onClick={() => confirm(`Delete ${m.name} from ${ENGINE[r]}? Saved experiments keep their answers.`) && remove(r, m.name)}>
                              <Trash2Icon />
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
          </CardContent>
        </Card>
      ))}
    </div>
  )
}
