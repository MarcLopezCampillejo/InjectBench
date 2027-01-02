import { useEffect, useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { Choice } from '@/components/Choice'
import { apiError, readLines, send } from '@/lib/api'
import { ENGINE, eta, gb, onCpu } from '@/lib/format'
import type { Hardware, Runtime } from '@/types'

// A downloaded model as GET /api/models/details gives it; null: the engine does not answer.
type Model = { name: string; size: number; family: string | null; parameters: string | null; quantization: string | null
  context: number | null; capabilities: string[]; loaded: boolean }
// completion: every chat model has it; trained_for_tool_use: LM Studio's name for tools.
const CAPABILITY: Record<string, string> = { completion: '', trained_for_tool_use: 'tools' }
// A model file or folder on this PC, as GET /api/models/inspect reads it before importing it.
type Found = { format: 'gguf' | 'safetensors' | 'lora'; name: string; size: number; architecture: string | null
  context: number | null; chat_template: boolean | null; base: string | null }

// A model deleted here, as GET /api/models/deleted keeps it. status: whether it is still online, when it was deleted.
type Deleted = { runtime: Runtime; name: string; size: number | null; quantization: string | null; deleted: string
  source: string | null; version: string | null; status: Status }
type Status = 'same' | 'other' | 'gone' | 'unknown'
const ORIGIN: Record<Status, string> = {
  same: 'You can download it again later: this same version is online.',
  other: 'Online there is another version now: this one cannot be downloaded again.',
  gone: 'It is not online (imported from this PC, or withdrawn): it cannot be downloaded again from here.',
  unknown: 'Could not check whether it is still online.',
}

// The bin of a model: asks first, telling whether the model could be downloaded again.
function DeleteModel({ runtime, name, onDelete }: { runtime: Runtime; name: string; onDelete: () => void }) {
  const [status, setStatus] = useState<Status | null>(null)
  async function check() {
    setStatus(null)
    const response = await fetch(`/api/models/origin/${runtime}/${encodeURIComponent(name)}`)
    setStatus(response.ok ? (await response.json()).status : 'unknown')
  }
  return (
    <AlertDialog onOpenChange={(open) => open && check()}>
      <AlertDialogTrigger
        render={<Button variant="ghost" size="icon-sm" aria-label={`Delete ${name}`} className="text-muted-foreground hover:text-red-700" />}>
        <Trash2Icon />
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {name} from {ENGINE[runtime]}?</AlertDialogTitle>
          <AlertDialogDescription>
            Saved experiments keep their answers.{' '}
            <span className={status && status !== 'same' ? 'text-amber-800' : undefined}>
              {status ? ORIGIN[status] : 'Checking whether it is still online…'}
            </span>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onDelete}>Delete</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

// The models of each engine with their details, and a form to download more. onChange: one was downloaded or
// deleted, so the Run form asks for its list again.
export function Models({ hardware, onChange }: { hardware: Hardware | null; onChange: () => void }) {
  const [models, setModels] = useState<Record<Runtime, Model[] | null> | null>(null)
  const [deleted, setDeleted] = useState<Deleted[]>([])
  const [name, setName] = useState('')
  const [progress, setProgress] = useState<{ model: string; runtime?: Runtime; done: number; total: number; eta?: string } | null>(null) // while downloading
  const [path, setPath] = useState('') // of a model to import
  const [found, setFound] = useState<Found | null>(null)
  const [target, setTarget] = useState<{ runtime: Runtime; name: string }>({ runtime: 'ollama', name: '' }) // where it goes
  const [importing, setImporting] = useState(false)
  const [loading, setLoading] = useState<string | null>(null) // runtime/name of the model being loaded
  const [picking, setPicking] = useState(false) // the system's file dialog is open
  const refresh = () => {
    fetch('/api/models/details').then((r) => r.json()).then(setModels)
    fetch('/api/models/deleted').then((r) => r.json()).then(setDeleted)
  }
  useEffect(() => {
    refresh()
  }, [])
  const vram = hardware?.gpus.reduce((sum, g) => sum + g.memory, 0)

  // url: pull, a new model; restore, a deleted one.
  async function download(url: string, body: object, model: string) {
    let start: { done: number; at: number } | undefined // of the first bytes: a resumed download does not start at 0
    let runtime: Runtime | undefined // the API picks it by the files of the model, and says it first
    setProgress({ model, done: 0, total: 0 })
    try {
      const response = await fetch(url, send(body))
      if (!response.ok) return toast.error(`Not downloaded: ${await apiError(response)}`)
      await readLines(response, (message) => {
        if (message.runtime) {
          runtime = message.runtime
          setProgress({ model, runtime, done: 0, total: 0 })
        } else if (message.error) toast.error(`${model} not downloaded: ${message.error}`)
        else if (message.ready) {
          if (message.changed) toast.warning(`${model} downloaded, but it is not the version you deleted: its answers may differ from your saved experiments`, { duration: 10000 })
          else toast.success(`${model} downloaded in ${ENGINE[runtime!]}`)
          setName('')
          refresh()
          onChange()
        } else {
          const { done, total } = message
          start ??= { done, at: Date.now() }
          setProgress({ model, runtime, done, total,
            eta: done > start.done ? eta((Date.now() - start.at) / 1000, done - start.done, total - done) : undefined })
        }
      })
    } finally {
      setProgress(null)
    }
  }

  async function load(r: Runtime, model: string) {
    setLoading(`${r}/${model}`)
    try {
      const response = await fetch('/api/models/load', send({ runtime: r, model }))
      if (!response.ok) return toast.error(`Not loaded: ${await apiError(response)}`)
      toast.success(`${model} loaded${onCpu((await response.json()).on_gpu)}`)
    } finally {
      setLoading(null)
      refresh() // also if it failed: the one before may be unloaded
    }
  }

  async function remove(r: Runtime, model: string) {
    const response = await fetch(`/api/models/${r}/${encodeURIComponent(model)}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not deleted: ${await apiError(response)}`)
    toast.success(`${model} deleted from ${ENGINE[r]}`)
    refresh()
    onChange()
  }

  async function forget(d: Deleted) {
    const response = await fetch(`/api/models/deleted/${d.runtime}/${encodeURIComponent(d.name)}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not forgotten: ${await apiError(response)}`)
    refresh()
  }
  // Not the ones installed again some other way.
  const missing = deleted.filter((d) => !models?.[d.runtime]?.some((m) => m.name === d.name))

  // What the file or folder holds, and where it can go: GGUF to Ollama or LM Studio, the rest to Transformers.
  async function check(path: string) {
    setFound(null)
    const response = await fetch(`/api/models/inspect?path=${encodeURIComponent(path.trim())}`)
    if (!response.ok) return toast.error(await apiError(response))
    const f: Found = await response.json()
    setFound(f)
    setTarget({ runtime: f.format === 'gguf' ? 'ollama' : 'transformers', name: f.name.toLowerCase().replace(/[^a-z0-9._-]+/g, '-') })
  }

  // The API opens the dialog: the browser's own never gives the real path.
  async function pick(folder: boolean) {
    setPicking(true)
    try {
      const response = await fetch(`/api/models/pick?folder=${folder}`, { method: 'POST' })
      if (!response.ok) return toast.error(await apiError(response))
      const { path } = await response.json()
      if (!path) return // cancelled
      setPath(path)
      await check(path)
    } finally {
      setPicking(false)
    }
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
          <CardDescription>
            Paste its link from Hugging Face, Ollama, ModelScope (GGUF only) or LM Studio. GGUF runs in Ollama (in LM Studio
            if the link is from there, or if Ollama is off and it is from Hugging Face), safetensors in Transformers.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={(e) => { e.preventDefault(); download('/api/models/pull', { model: name.trim() }, name.trim()) }} className="flex items-center gap-2">
            <Input aria-label="Model link" className="flex-1" placeholder="https://huggingface.co/user/model" value={name} onChange={(e) => setName(e.target.value)} />
            <Button type="submit" disabled={!name.trim() || !!progress}>Download</Button>
          </form>
          {progress && (
            // No total yet (Ollama reading the manifest): an indeterminate bar.
            <Progress value={progress.total ? (100 * progress.done) / progress.total : null}>
              <ProgressLabel>
                {progress.model}{progress.runtime && ` · ${ENGINE[progress.runtime]}`}{progress.total ? ` · ${gb(progress.done)} / ${gb(progress.total)}` : ' · downloading…'}{progress.eta && ` · ${progress.eta}`}
              </ProgressLabel>
            </Progress>
          )}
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
          <form onSubmit={(e) => { e.preventDefault(); check(path) }} className="flex items-center gap-2">
            <Input aria-label="Path" className="flex-1" placeholder="/home/you/models/model.gguf or a folder" value={path}
              onChange={(e) => { setPath(e.target.value); setFound(null) }} />
            <Button type="button" variant="outline" disabled={picking} onClick={() => pick(false)}>File…</Button>
            <Button type="button" variant="outline" disabled={picking} onClick={() => pick(true)}>Folder…</Button>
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
                        <td className="py-1">
                          <div className="flex items-center justify-end gap-1">
                            {!m.loaded && (
                              <Button variant="outline" size="sm" aria-label={`Load ${m.name}`} disabled={!!loading} onClick={() => load(r, m.name)}>
                                {loading === `${r}/${m.name}` ? 'Loading…' : 'Load'}
                              </Button>
                            )}
                            <DeleteModel runtime={r} name={m.name} onDelete={() => remove(r, m.name)} />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
          </CardContent>
        </Card>
      ))}
      {missing.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Deleted models</CardTitle>
            <CardDescription>Only what it takes to download them again is kept.</CardDescription>
          </CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left">
                  <th className="py-1 font-medium">Model</th>
                  <th className="py-1 font-medium">Engine</th>
                  <th className="py-1 font-medium">Quantization</th>
                  <th className="py-1 text-right font-medium">Size</th>
                  <th className="py-1 pl-4 font-medium">Deleted</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {missing.map((d) => (
                  <tr key={`${d.runtime}/${d.name}`} className="border-b">
                    <td className="py-1 pr-2">
                      {d.name}
                      {!d.source && d.version && <span className="block text-xs text-muted-foreground">Still in {d.version}: import it again</span>}
                      {d.status === 'other' && <span className="block text-xs text-amber-800">another version is online</span>}
                    </td>
                    <td className="py-1">{ENGINE[d.runtime]}</td>
                    <td className="py-1">{d.quantization ?? '—'}</td>
                    <td className="py-1 text-right">{d.size ? gb(d.size) : '—'}</td>
                    <td className="py-1 pl-4">{d.deleted}</td>
                    <td className="space-x-2 py-1 text-right">
                      {d.source && d.status !== 'gone'
                        ? <Button variant="outline" size="sm" disabled={!!progress} onClick={() => download('/api/models/restore', { runtime: d.runtime, model: d.name }, d.name)}>Download again</Button>
                        : <span className="text-xs text-muted-foreground">Not online</span>}
                      <Button variant="ghost" size="sm" onClick={() => forget(d)}>Forget</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
