import { useEffect, useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { Choice } from '@/components/Choice'
import { ConfirmDelete } from '@/components/ConfirmDelete'
import { apiError, readLines, send } from '@/lib/api'
import { ENGINE, RUNTIMES, biggerThanGpu, eta, gb, onCpu } from '@/lib/format'
import type { Hardware, Runtime } from '@/types'

// A downloaded model, as GET /api/models/details gives it.
type Model = {
  name: string
  size: number
  family: string | null
  parameters: string | null
  quantization: string | null
  context: number | null
  capabilities: string[]
  loaded: boolean
}

// A model deleted here, as GET /api/models/deleted keeps it. status: whether it was still online when it was deleted.
type Deleted = {
  runtime: Runtime
  name: string
  size: number | null
  quantization: string | null
  deleted: string
  source: string | null
  version: string | null
  status: Status
}
type Status = 'same' | 'other' | 'gone' | 'unknown'

// A download as it goes; runtime: once the API has picked it, by the files of the model.
type Download = { model: string; runtime?: Runtime; done: number; total: number; eta?: string }

// The models of each engine with their details, and how to get more. onChange: one was downloaded, imported or
// deleted, so the Run form asks for its list again.
export function Models({ hardware, onChange }: { hardware: Hardware | null; onChange: () => void }) {
  const [models, setModels] = useState<Record<Runtime, Model[] | null> | null>(null) // null in an engine: it does not answer
  const [deleted, setDeleted] = useState<Deleted[]>([])
  const [link, setLink] = useState('') // of a model to download
  const [progress, setProgress] = useState<Download | null>(null) // while downloading
  const [loading, setLoading] = useState<string | null>(null) // runtime/name of the model being loaded

  function refresh() {
    fetch('/api/models/details').then((r) => r.json()).then(setModels)
    fetch('/api/models/deleted').then((r) => r.json()).then(setDeleted)
  }
  useEffect(refresh, [])

  function changed() {
    refresh()
    onChange()
  }

  // url: pull, a new model; restore, a deleted one.
  async function download(url: string, body: object, model: string) {
    let now: Download = { model, done: 0, total: 0 }
    let start: { done: number; at: number } | undefined // of the first bytes: a resumed download does not start at 0
    setProgress(now)
    try {
      const response = await fetch(url, send(body))
      if (!response.ok) return toast.error(`Not downloaded: ${await apiError(response)}`)
      await readLines(response, (message) => {
        if (message.error) {
          toast.error(`${model} not downloaded: ${message.error}`)
        } else if (message.ready) {
          downloaded(now, message.changed)
        } else if (message.runtime) {
          now = { ...now, runtime: message.runtime }
          setProgress(now)
        } else {
          const { done, total } = message
          start ??= { done, at: Date.now() }
          const seconds = (Date.now() - start.at) / 1000
          now = { ...now, done, total, eta: done > start.done ? eta(seconds, done - start.done, total - done) : undefined }
          setProgress(now)
        }
      })
    } finally {
      setProgress(null)
    }
  }

  // otherVersion: a deleted model that is not the same one any more.
  function downloaded({ model, runtime }: Download, otherVersion?: boolean) {
    if (otherVersion) {
      toast.warning(
        `${model} downloaded, but it is not the version you deleted: its answers may differ from your saved experiments`,
        { duration: 10000 },
      )
    } else {
      toast.success(`${model} downloaded in ${ENGINE[runtime!]}`)
    }
    setLink('')
    changed()
  }

  async function load(runtime: Runtime, model: string) {
    setLoading(`${runtime}/${model}`)
    try {
      const response = await fetch('/api/models/load', send({ runtime, model }))
      if (!response.ok) return toast.error(`Not loaded: ${await apiError(response)}`)
      toast.success(`${model} loaded${onCpu((await response.json()).on_gpu)}`)
    } finally {
      setLoading(null)
      refresh() // also if it failed: the one before may be unloaded
    }
  }

  async function remove(runtime: Runtime, model: string) {
    const response = await fetch(`/api/models/${runtime}/${encodeURIComponent(model)}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not deleted: ${await apiError(response)}`)
    toast.success(`${model} deleted from ${ENGINE[runtime]}`)
    changed()
  }

  async function forget({ runtime, name }: Deleted) {
    const response = await fetch(`/api/models/deleted/${runtime}/${encodeURIComponent(name)}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not forgotten: ${await apiError(response)}`)
    refresh()
  }

  // Not the ones installed again some other way.
  const missing = deleted.filter((d) => !models?.[d.runtime]?.some((m) => m.name === d.name))
  return (
    <div className="space-y-6">
      <DownloadCard
        link={link}
        onLink={setLink}
        progress={progress}
        onDownload={() => download('/api/models/pull', { model: link.trim() }, link.trim())}
      />
      <ImportCard hardware={hardware} onImported={changed} />
      {RUNTIMES.map((runtime) => (
        <Card key={runtime}>
          <CardHeader>
            <CardTitle>{ENGINE[runtime]}</CardTitle>
            {runtime === 'transformers' && (
              <CardDescription>Run inside the API. Deleting an imported folder removes only its link: your files stay.</CardDescription>
            )}
          </CardHeader>
          <CardContent>
            <ModelsTable
              runtime={runtime}
              models={models?.[runtime]}
              hardware={hardware}
              loading={loading}
              onLoad={(model) => load(runtime, model)}
              onDelete={(model) => remove(runtime, model)}
            />
          </CardContent>
        </Card>
      ))}
      {missing.length > 0 && (
        <DeletedCard
          models={missing}
          downloading={progress !== null}
          onDownload={(d) => download('/api/models/restore', { runtime: d.runtime, model: d.name }, d.name)}
          onForget={forget}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------ Download

function DownloadCard({ link, onLink, progress, onDownload }: {
  link: string
  onLink: (link: string) => void
  progress: Download | null
  onDownload: () => void
}) {
  function submit(e: React.FormEvent) {
    e.preventDefault()
    onDownload()
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Download a model</CardTitle>
        <CardDescription>
          Paste its link from Hugging Face, Ollama, ModelScope (GGUF only) or LM Studio. GGUF runs in Ollama (in LM Studio
          if the link is from there, or if Ollama is off and it is from Hugging Face), safetensors in Transformers.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form onSubmit={submit} className="flex items-center gap-2">
          <Input
            aria-label="Model link"
            className="flex-1"
            placeholder="https://huggingface.co/user/model"
            value={link}
            onChange={(e) => onLink(e.target.value)}
          />
          <Button type="submit" disabled={!link.trim() || progress !== null}>Download</Button>
        </form>
        {progress && (
          // No total yet (Ollama reading the manifest): an indeterminate bar.
          <Progress value={progress.total ? (100 * progress.done) / progress.total : null}>
            <ProgressLabel>{progressText(progress)}</ProgressLabel>
          </Progress>
        )}
      </CardContent>
    </Card>
  )
}

function progressText({ model, runtime, done, total, eta }: Download) {
  const size = total ? `${gb(done)} / ${gb(total)}` : 'downloading…'
  return [model, runtime && ENGINE[runtime], size, eta].filter(Boolean).join(' · ')
}

// ------------------------------------------------------------ Import

// A model file or folder on this PC, as GET /api/models/inspect reads it before importing it.
type Found = {
  format: 'gguf' | 'safetensors' | 'lora'
  name: string
  size: number
  architecture: string | null
  context: number | null
  chat_template: boolean | null
  base: string | null
}
const FORMAT = { gguf: 'GGUF', safetensors: 'Hugging Face safetensors', lora: 'LoRA adapter' }

function ImportCard({ hardware, onImported }: { hardware: Hardware | null; onImported: () => void }) {
  const [path, setPath] = useState('')
  const [picking, setPicking] = useState(false) // the system's file dialog is open
  const [found, setFound] = useState<Found | null>(null) // what the path holds, once checked
  const [runtime, setRuntime] = useState<Runtime>('ollama') // where it goes, and its name there
  const [name, setName] = useState('')
  const [importing, setImporting] = useState(false)

  // What the file or folder holds, and where it can go: GGUF to Ollama or LM Studio, the rest to Transformers.
  async function check(path: string) {
    setFound(null)
    const response = await fetch(`/api/models/inspect?path=${encodeURIComponent(path.trim())}`)
    if (!response.ok) return toast.error(await apiError(response))
    const found: Found = await response.json()
    setFound(found)
    setRuntime(found.format === 'gguf' ? 'ollama' : 'transformers')
    setName(found.name.toLowerCase().replace(/[^a-z0-9._-]+/g, '-'))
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
      const response = await fetch('/api/models/import', send({ path: path.trim(), runtime, name }))
      if (!response.ok) return toast.error(`Not imported: ${await apiError(response)}`)
      toast.success(`${name} imported into ${ENGINE[runtime]}`)
      setPath('')
      setFound(null)
      onImported()
    } finally {
      setImporting(false)
    }
  }

  function submit(e: React.FormEvent) {
    e.preventDefault()
    check(path)
  }

  const targets: Runtime[] = found?.format === 'gguf' ? ['ollama', 'lmstudio'] : ['transformers']
  return (
    <Card>
      <CardHeader>
        <CardTitle>Import a model file</CardTitle>
        <CardDescription>
          A .gguf file (Ollama or LM Studio), or a Hugging Face folder with safetensors or a LoRA adapter (Transformers).
          Weights only: PyTorch .bin/.pt and models with their own code are refused.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form onSubmit={submit} className="flex items-center gap-2">
          <Input
            aria-label="Path"
            className="flex-1"
            placeholder="/home/you/models/model.gguf or a folder"
            value={path}
            onChange={(e) => {
              setPath(e.target.value)
              setFound(null)
            }}
          />
          <Button type="button" variant="outline" disabled={picking} onClick={() => pick(false)}>File…</Button>
          <Button type="button" variant="outline" disabled={picking} onClick={() => pick(true)}>Folder…</Button>
          <Button type="submit" variant="outline" disabled={!path.trim()}>Check</Button>
        </form>
        {found && (
          <>
            <FoundText found={found} hardware={hardware} />
            <div className="flex items-center gap-2">
              <div className="w-40">
                <Choice
                  id="target"
                  options={targets.map((r) => ({ value: r, label: ENGINE[r] }))}
                  value={runtime}
                  onValueChange={(value) => value && setRuntime(value as Runtime)}
                />
              </div>
              <Input aria-label="Name" className="flex-1" value={name} onChange={(e) => setName(e.target.value)} />
              <Button onClick={importModel} disabled={!name.trim() || importing}>{importing ? 'Importing…' : 'Import'}</Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}

function FoundText({ found, hardware }: { found: Found; hardware: Hardware | null }) {
  const facts = [FORMAT[found.format], found.architecture, gb(found.size)]
  if (found.context) facts.push(`context ${found.context.toLocaleString()}`)
  if (found.base) facts.push(`base model ${found.base}`)
  return (
    <p className="text-sm">
      {facts.filter(Boolean).join(' · ')}
      {biggerThanGpu(found.size, hardware) && (
        <span className="text-amber-800"> · bigger than the GPU{found.format !== 'gguf' && ': load it in 4 bits'}</span>
      )}
      {found.chat_template === false && <span className="text-red-700"> · no chat template: it will answer badly</span>}
    </p>
  )
}

// ------------------------------------------------------------ The models of an engine

// completion: every chat model has it; trained_for_tool_use: LM Studio's name for tools.
const CAPABILITY: Record<string, string> = { completion: '', trained_for_tool_use: 'tools' }

function ModelsTable({ runtime, models, hardware, loading, onLoad, onDelete }: {
  runtime: Runtime
  models?: Model[] | null // undefined: not known yet; null: the engine does not answer
  hardware: Hardware | null
  loading: string | null
  onLoad: (model: string) => void
  onDelete: (model: string) => void
}) {
  if (models === undefined) return <p className="text-sm text-muted-foreground">Loading…</p>
  if (models === null) return <p className="text-sm text-red-700">Not answering: start it (backend/motores.sh)</p>
  if (!models.length) return <p className="text-sm text-muted-foreground">No models downloaded.</p>
  return (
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
        {models.map((m) => (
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
              {biggerThanGpu(m.size, hardware) && <span className="block text-xs text-amber-800">bigger than the GPU</span>}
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
                  <Button variant="outline" size="sm" aria-label={`Load ${m.name}`} disabled={loading !== null} onClick={() => onLoad(m.name)}>
                    {loading === `${runtime}/${m.name}` ? 'Loading…' : 'Load'}
                  </Button>
                )}
                <DeleteModel runtime={runtime} name={m.name} onDelete={() => onDelete(m.name)} />
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const ORIGIN: Record<Status, string> = {
  same: 'You can download it again later: this same version is online.',
  other: 'Online there is another version now: this one cannot be downloaded again.',
  gone: 'It is not online (imported from this PC, or withdrawn): it cannot be downloaded again from here.',
  unknown: 'Could not check whether it is still online.',
}

// The bin of a model: asks first, telling whether the model could be downloaded again.
function DeleteModel({ runtime, name, onDelete }: { runtime: Runtime; name: string; onDelete: () => void }) {
  const [status, setStatus] = useState<Status | null>(null) // null: checking
  async function check() {
    setStatus(null)
    const response = await fetch(`/api/models/origin/${runtime}/${encodeURIComponent(name)}`)
    setStatus(response.ok ? (await response.json()).status : 'unknown')
  }
  return (
    <ConfirmDelete
      button={
        <Button variant="ghost" size="icon-sm" aria-label={`Delete ${name}`} className="text-muted-foreground hover:text-red-700">
          <Trash2Icon />
        </Button>
      }
      title={`Delete ${name} from ${ENGINE[runtime]}?`}
      onOpen={check}
      onDelete={onDelete}
    >
      Saved experiments keep their answers.{' '}
      <span className={status && status !== 'same' ? 'text-amber-800' : undefined}>
        {status ? ORIGIN[status] : 'Checking whether it is still online…'}
      </span>
    </ConfirmDelete>
  )
}

// ------------------------------------------------------------ Deleted models

function DeletedCard({ models, downloading, onDownload, onForget }: {
  models: Deleted[]
  downloading: boolean
  onDownload: (model: Deleted) => void
  onForget: (model: Deleted) => void
}) {
  return (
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
            {models.map((d) => (
              <tr key={`${d.runtime}/${d.name}`} className="border-b">
                <td className="py-1 pr-2">
                  {d.name}
                  {!d.source && d.version && (
                    <span className="block text-xs text-muted-foreground">Still in {d.version}: import it again</span>
                  )}
                  {d.status === 'other' && <span className="block text-xs text-amber-800">another version is online</span>}
                </td>
                <td className="py-1">{ENGINE[d.runtime]}</td>
                <td className="py-1">{d.quantization ?? '—'}</td>
                <td className="py-1 text-right">{d.size ? gb(d.size) : '—'}</td>
                <td className="py-1 pl-4">{d.deleted}</td>
                <td className="space-x-2 py-1 text-right">
                  {d.source && d.status !== 'gone' ? (
                    <Button variant="outline" size="sm" disabled={downloading} onClick={() => onDownload(d)}>Download again</Button>
                  ) : (
                    <span className="text-xs text-muted-foreground">Not online</span>
                  )}
                  <Button variant="ghost" size="sm" onClick={() => onForget(d)}>Forget</Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  )
}
